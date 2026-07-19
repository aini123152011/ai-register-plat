"""远端对接与 auth 导出单元测试。"""

from __future__ import annotations

from rmf_remote.cpa import normalize_cpa_config
from rmf_remote.export_auth import accounts_to_auth_parts, build_auth_json_bytes
from rmf_remote.grok2api import normalize_grok2api_config
from rmf_remote.http_util import normalize_origin


def test_normalize_origin_management_html() -> None:
    """management.html 链接收敛为 origin。"""
    u = normalize_origin("https://cpa.example.com/management.html#/plugin-pages/x")
    assert u == "https://cpa.example.com"


def test_build_auth_json() -> None:
    """可从 token 组装 auth.json。"""
    name, data = build_auth_json_bytes(
        access_token="access-token-value",
        refresh_token="refresh",
        email="a@b.com",
        sso="sso-jwt",
    )
    assert name.endswith(".json")
    assert b"access-token-value" in data
    assert b"a@b.com" in data


def test_accounts_to_parts_skip_empty() -> None:
    """无 secrets 账号被跳过。"""
    parts, skipped = accounts_to_auth_parts(
        [
            {"email": "x@y.com", "secrets": {}},
            {
                "email": "ok@y.com",
                "secrets": {"access_token": "tok", "refresh_token": "r"},
            },
        ]
    )
    assert len(parts) == 1
    assert skipped and skipped[0]["email"] == "x@y.com"


def test_normalize_configs() -> None:
    """配置规范化。"""
    c = normalize_cpa_config(
        {"base_url": "https://cpa.test/management.html", "management_key": "k", "limit": 10}
    )
    assert c["base_url"] == "https://cpa.test"
    g = normalize_grok2api_config(
        {"base_url": "http://127.0.0.1:36214/", "username": "u", "password": "p"}
    )
    assert g["base_url"] == "http://127.0.0.1:36214"
