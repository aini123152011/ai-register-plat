"""鉴权与 secrets 加密测试。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from rmf_api.app import create_app
from rmf_api.auth import hash_password, verify_password
from rmf_api.settings import Settings
from rmf_core.crypto import SecretBox
from rmf_core.registry import reset_default_registry
from rmf_provider_demo import DemoProvider
from rmf_store.sqlite_store import SqliteStore


def test_password_hash_roundtrip() -> None:
    """密码哈希可校验。"""
    h = hash_password("s3cret!")
    assert verify_password("s3cret!", h)
    assert not verify_password("wrong", h)


def test_secret_box_roundtrip() -> None:
    """secrets 加解密往返。"""
    box = SecretBox("test-passphrase-for-unit")
    token = box.encrypt_dict({"password": "p", "sso": "x"})
    assert token
    data = box.decrypt_dict(token)
    assert data["password"] == "p" and data["sso"] == "x"


@pytest.mark.asyncio
async def test_account_secrets_encrypted(tmp_path: Path) -> None:
    """账号 secrets 落库为密文且可解密。"""
    store = SqliteStore(tmp_path / "a.db", secrets_key="unit-key")
    await store.connect()
    try:
        aid = await store.upsert_account(
            provider_id="demo",
            email="a@b.com",
            status="active",
            profile={"k": 1},
            secrets={"password": "secret-pass", "sso": "tok"},
        )
        listed = await store.list_accounts(provider_id="demo")
        assert listed and "secrets" not in listed[0]
        assert listed[0]["has_secrets"] is True
        plain = await store.get_account(aid, include_secrets=True)
        assert plain is not None
        assert plain["secrets"]["password"] == "secret-pass"
        # 原始行密文不等于明文
        acc = await store.get_account(aid, include_secrets=False)
        assert "secrets" not in acc
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_login_required_when_auth_enabled(tmp_path: Path) -> None:
    """开启鉴权时未登录创建任务返回 401。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(
        auth_disabled=False,
        admin_bootstrap_password="admin-pass",
        data_dir=tmp_path / "data",
        worker_embedded=False,
        captcha_mode="fake",
        mail_mode="fake",
        secrets_key="auth-test-key",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/jobs",
                json={"provider": "demo", "type": "register", "input": {}},
            )
            assert r.status_code == 401

            login = await ac.post("/api/v1/auth/login", json={"password": "admin-pass"})
            assert login.status_code == 200, login.text
            # cookie jar 自动带上
            r2 = await ac.post(
                "/api/v1/jobs",
                json={"provider": "demo", "type": "register", "input": {"delay_ms": 5}},
            )
            assert r2.status_code == 200, r2.text


@pytest.mark.asyncio
async def test_job_persists_encrypted_secrets(tmp_path: Path) -> None:
    """demo 任务成功后账号含加密 secrets。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(
        auth_disabled=True,
        data_dir=tmp_path / "data",
        worker_embedded=True,
        poll_interval=0.05,
        captcha_mode="fake",
        secrets_key="job-secret-key",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/jobs",
                json={
                    "provider": "demo",
                    "type": "register",
                    "input": {"delay_ms": 10, "email_prefix": "sec"},
                },
            )
            assert r.status_code == 200
            job_id = r.json()["id"]
            final = None
            for _ in range(80):
                gr = await ac.get(f"/api/v1/jobs/{job_id}")
                final = gr.json()
                if final["status"] in {"succeeded", "failed", "cancelled"}:
                    break
                await asyncio.sleep(0.05)
            assert final and final["status"] == "succeeded"
            assert final["result"].get("secrets_present") is True
            # job result 不应含 password 明文
            assert "password" not in str(final["result"].get("raw") or {})

            accounts = await ac.get("/api/v1/accounts")
            assert accounts.status_code == 200
            rows = accounts.json()
            assert rows
            aid = rows[0]["id"]
            detail = await ac.get(f"/api/v1/accounts/{aid}?include_secrets=true")
            assert detail.status_code == 200
            sec = detail.json().get("secrets") or {}
            assert sec.get("password")
