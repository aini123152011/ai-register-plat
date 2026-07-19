"""兼容旧名：转发到 paths.ensure_legacy_imports。"""

from __future__ import annotations

from pathlib import Path

from rmf_provider_xai.paths import ensure_legacy_imports


def ensure_xconsole_on_path() -> Path:
    """确保可 import xconsole_client，返回 grok-build-auth 目录。"""
    return ensure_legacy_imports()["auth_root"]