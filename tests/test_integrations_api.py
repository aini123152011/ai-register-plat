"""集成配置 API 测试（不连真实远端）。"""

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
    """关闭鉴权客户端。"""
    reset_default_registry([DemoProvider()])
    settings = Settings(
        auth_disabled=True,
        data_dir=tmp_path / "data",
        worker_embedded=False,
        captcha_mode="fake",
        secrets_key="remote-test-key",
    )
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.mark.asyncio
async def test_save_cpa_and_g2a_config(client: AsyncClient) -> None:
    """可保存并读回脱敏配置。"""
    r = await client.put(
        "/api/v1/integrations/cpa",
        json={
            "base_url": "https://cpa.example/management.html#/x",
            "management_key": "secret-key-1",
        },
    )
    assert r.status_code == 200, r.text
    cfg = r.json()["config"]
    assert cfg["base_url"] == "https://cpa.example"
    assert cfg["management_key"] == "********"
    assert cfg["management_key_set"] is True

    g = await client.put(
        "/api/v1/integrations/grok2api",
        json={
            "base_url": "http://127.0.0.1:36214",
            "username": "admin",
            "password": "pass-1",
        },
    )
    assert g.status_code == 200, g.text
    gcfg = g.json()["config"]
    assert gcfg["username"] == "admin"
    assert gcfg["password"] == "********"

    rb = await client.put(
        "/api/v1/integrations/remote-backend",
        json={"backend": "cpa"},
    )
    assert rb.status_code == 200
    assert rb.json()["backend"] == "cpa"
