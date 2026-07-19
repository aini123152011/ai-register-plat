"""xAI flow 模块 dry 路径与导入测试。"""

from __future__ import annotations

import pytest

from rmf_provider_xai.paths import ensure_legacy_imports
from rmf_provider_xai.provider import XaiProvider


def test_legacy_paths_resolve() -> None:
    """能解析到 grok-build-auth。"""
    paths = ensure_legacy_imports()
    assert (paths["auth_root"] / "xconsole_client").is_dir()


def test_xai_export_profiles() -> None:
    """导出配置包含 grok2api_auth。"""
    p = XaiProvider()
    assert "grok2api_auth" in p.export_profiles()
    assert "sso_raw" in p.export_profiles()


def test_import_xconsole() -> None:
    """可 import xconsole_client。"""
    ensure_legacy_imports()
    from xconsole_client import XConsoleAuthClient  # noqa: F401
    from xconsole_client import config as C

    assert C.TURNSTILE_SITEKEY.startswith("0x")
