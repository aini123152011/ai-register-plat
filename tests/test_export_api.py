"""导出与远端状态 API 测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from rmf_api.app import create_app
from rmf_api.settings import Settings
from rmf_core.registry import reset_default_registry
from rmf_provider_demo import DemoProvider
from rmf_store.sqlite_store import SqliteStore


@pytest.fixture
async def client(tmp_path: Path):
    """关闭鉴权。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(
        auth_disabled=True,
        data_dir=tmp_path / "data",
        worker_embedded=True,
        poll_interval=0.05,
        captcha_mode="fake",
        secrets_key="exp-key",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.mark.asyncio
async def test_export_zip_after_demo_job(client: AsyncClient) -> None:
    """demo 注册后可导出 zip。"""
    import asyncio

    r = await client.post(
        "/api/v1/jobs",
        json={"provider": "demo", "type": "register", "input": {"delay_ms": 10, "email_prefix": "z"}},
    )
    assert r.status_code == 200
    job_id = r.json()["id"]
    for _ in range(60):
        j = (await client.get(f"/api/v1/jobs/{job_id}")).json()
        if j["status"] in {"succeeded", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.05)
    assert j["status"] == "succeeded"
    email = j["result"]["email"]
    exp = await client.post(
        "/api/v1/exports/zip",
        json={"emails": [email], "include_auth": True, "include_sso": True},
    )
    assert exp.status_code == 200, exp.text
    assert exp.headers.get("content-type", "").startswith("application/zip")
    assert exp.content[:2] == b"PK"


@pytest.mark.asyncio
async def test_apply_remote_status_rows(tmp_path: Path) -> None:
    """远端状态可写回账号。"""
    store = SqliteStore(tmp_path / "r.db", secrets_key="k")
    await store.connect()
    try:
        await store.upsert_account(
            provider_id="xai",
            email="r@test.com",
            status="active",
            profile={},
            secrets={"sso": "x"},
        )
        n = await store.apply_remote_status_rows(
            [
                {
                    "email": "r@test.com",
                    "classification": "reauth",
                    "action": "relogin",
                    "message": "need login",
                }
            ],
            backend="cpa",
        )
        assert n == 1
        acc = await store.get_account(
            (await store.list_accounts())[0]["id"], include_secrets=False
        )
        assert acc["remote_status"]["classification"] == "reauth"
        assert acc["remote_status"]["backend"] == "cpa"
    finally:
        await store.close()
