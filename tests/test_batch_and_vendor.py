"""batch jobs + vendor path tests."""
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
    reset_default_registry([DemoProvider()])
    settings = Settings(auth_disabled=True, data_dir=tmp_path/"data", worker_embedded=False, captcha_mode="fake", secrets_key="k")
    app = create_app(settings=settings, ensure_demo=True)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac

@pytest.mark.asyncio
async def test_batch_create(client: AsyncClient):
    r = await client.post("/api/v1/jobs/batch", json={
        "provider": "demo",
        "type": "register",
        "count": 3,
        "base_input": {"delay_ms": 5, "dry_run": True},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 3
    assert len(body["jobs"]) == 3

def test_vendor_paths():
    from rmf_provider_xai.paths import ensure_legacy_imports
    from rmf_mail.legacy_path import ensure_moemail_importable
    from rmf_captcha_local.cli import find_solver_dir
    p = ensure_legacy_imports()
    m = ensure_moemail_importable()
    s = find_solver_dir()
    assert (p["auth_root"] / "xconsole_client").is_dir()
    assert (m / "moemail.py").is_file()
    assert (s / "api_solver.py").is_file()
    assert "vendor" in str(p["auth_root"]) or "grok-build-auth" in str(p["auth_root"])
