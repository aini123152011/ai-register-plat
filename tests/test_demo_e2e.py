"""Demo Provider 端到端：提交任务直到成功。"""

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


@pytest.fixture
async def client(tmp_path: Path):
    """带 lifespan + 内嵌 worker 的测试客户端。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(auth_disabled=True, 
        data_dir=tmp_path / "data",
        worker_embedded=True,
        poll_interval=0.05,
        worker_id="test-worker",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.mark.asyncio
async def test_health_and_providers(client: AsyncClient) -> None:
    """健康检查与 Provider 列表包含 demo。"""
    r = await client.get("/api/v1/system/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "demo" in body["providers"]

    r2 = await client.get("/api/v1/providers")
    assert r2.status_code == 200
    ids = [p["id"] for p in r2.json()]
    assert "demo" in ids


@pytest.mark.asyncio
async def test_demo_register_job_succeeds(client: AsyncClient) -> None:
    """创建 demo 注册任务并等待 succeeded。"""
    r = await client.post(
        "/api/v1/jobs",
        json={
            "provider": "demo",
            "type": "register",
            "input": {"email_prefix": "qa", "delay_ms": 10},
            "idempotency_key": "test-demo-1",
        },
    )
    assert r.status_code == 200, r.text
    job = r.json()
    job_id = job["id"]
    assert job["status"] == "queued"

    final = None
    for _ in range(100):
        gr = await client.get(f"/api/v1/jobs/{job_id}")
        assert gr.status_code == 200
        final = gr.json()
        if final["status"] in {"succeeded", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.05)

    assert final is not None
    assert final["status"] == "succeeded", final
    assert final["result"].get("email", "").startswith("qa-")

    er = await client.get(f"/api/v1/jobs/{job_id}/events")
    assert er.status_code == 200
    stages = [e["stage"] for e in er.json()]
    assert "captcha" in stages or "probe" in stages
    assert "done" in stages


@pytest.mark.asyncio
async def test_unknown_provider_rejected(client: AsyncClient) -> None:
    """未知 Provider 返回 400。"""
    r = await client.post(
        "/api/v1/jobs",
        json={"provider": "nope", "type": "register", "input": {}},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"


@pytest.mark.asyncio
async def test_idempotent_enqueue(client: AsyncClient) -> None:
    """相同幂等键返回同一任务 id。"""
    payload = {
        "provider": "demo",
        "type": "register",
        "input": {"delay_ms": 5},
        "idempotency_key": "same-key-once",
    }
    r1 = await client.post("/api/v1/jobs", json=payload)
    r2 = await client.post("/api/v1/jobs", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
