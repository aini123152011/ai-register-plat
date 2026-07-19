"""管理台相关 API：任务列表 / 取消 / 静态页。"""

from __future__ import annotations

from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from rmf_api.app import create_app
from rmf_api.settings import Settings
from rmf_core.registry import reset_default_registry
from rmf_provider_demo import DemoProvider


@pytest.fixture
async def client(tmp_path: Path):
    """关闭鉴权的测试客户端。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(
        auth_disabled=True,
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
async def test_list_and_cancel_job(client: AsyncClient) -> None:
    """可列出任务并取消排队任务。"""
    r = await client.post(
        "/api/v1/jobs",
        json={"provider": "demo", "type": "register", "input": {"delay_ms": 5000}},
    )
    assert r.status_code == 200
    job_id = r.json()["id"]

    listed = await client.get("/api/v1/jobs")
    assert listed.status_code == 200
    ids = [j["id"] for j in listed.json()]
    assert job_id in ids

    # 尽快取消（可能已 running）
    cr = await client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert cr.status_code == 200
    assert cr.json()["id"] == job_id


@pytest.mark.asyncio
async def test_admin_index_served(client: AsyncClient) -> None:
    """管理台 HTML 可访问。"""
    r = await client.get("/admin/")
    assert r.status_code == 200
    assert "RMF" in r.text or "管理台" in r.text or "text/html" in r.headers.get("content-type", "")
    css = await client.get("/admin/assets/app.css")
    assert css.status_code == 200
    assert "--accent" in css.text
    js = await client.get("/admin/assets/app.js")
    assert js.status_code == 200
    assert "loadJobs" in js.text or "api/v1" in js.text or "auth/login" in js.text
