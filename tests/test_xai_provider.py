"""xAI Provider 测试（默认 dry_run，无外网）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from rmf_api.app import create_app
from rmf_api.settings import Settings
from rmf_core.registry import reset_default_registry
from rmf_provider_demo import DemoProvider
from rmf_provider_xai import XaiProvider


@pytest.fixture
async def client(tmp_path: Path):
    """注册 demo + xai 的测试客户端。"""
    reset_default_registry([DemoProvider(), XaiProvider()])
    settings = Settings(auth_disabled=True, 
        data_dir=tmp_path / "data",
        worker_embedded=True,
        poll_interval=0.05,
        captcha_mode="fake",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.mark.asyncio
async def test_providers_include_xai(client: AsyncClient) -> None:
    """Provider 列表含 xai。"""
    r = await client.get("/api/v1/providers")
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert "xai" in ids and "demo" in ids


@pytest.mark.asyncio
async def test_xai_dry_run_register(client: AsyncClient) -> None:
    """xAI dry_run 注册任务成功。"""
    r = await client.post(
        "/api/v1/jobs",
        json={
            "provider": "xai",
            "type": "register",
            "input": {"dry_run": True},
            "idempotency_key": "xai-dry-1",
        },
    )
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    final = None
    for _ in range(80):
        gr = await client.get(f"/api/v1/jobs/{job_id}")
        final = gr.json()
        if final["status"] in {"succeeded", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.05)
    assert final is not None
    assert final["status"] == "succeeded", final
    assert "example.test" in (final["result"].get("email") or "")


@pytest.mark.asyncio
async def test_xai_dry_run_relogin(client: AsyncClient) -> None:
    """xAI dry_run 重登成功。"""
    r = await client.post(
        "/api/v1/jobs",
        json={
            "provider": "xai",
            "type": "relogin",
            "input": {
                "dry_run": True,
                "email": "a@b.com",
                "password": "Secret123!",
                "account": {"email": "a@b.com", "password": "Secret123!"},
            },
        },
    )
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    final = None
    for _ in range(80):
        gr = await client.get(f"/api/v1/jobs/{job_id}")
        final = gr.json()
        if final["status"] in {"succeeded", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.05)
    assert final is not None
    assert final["status"] == "succeeded", final
