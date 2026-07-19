"""导出 ZIP、远端状态归类测试。"""

from __future__ import annotations

import zipfile
from io import BytesIO

from rmf_remote.export_zip import build_export_zip
from rmf_remote.status_sync import classify_cpa_row, classify_g2a_account


def test_build_export_zip_contains_files() -> None:
    """ZIP 含 auth 与 sso 清单。"""
    accounts = [
        {
            "email": "a@b.com",
            "secrets": {
                "access_token": "tok-a",
                "refresh_token": "ref-a",
                "sso": "sso-a",
            },
        }
    ]
    data = build_export_zip(accounts)
    with zipfile.ZipFile(BytesIO(data)) as zf:
        names = zf.namelist()
        assert any(n.startswith("auth_files/") for n in names)
        assert "sso_list.txt" in names
        assert "manifest.json" in names
        sso = zf.read("sso_list.txt").decode()
        assert "a@b.com" in sso and "sso-a" in sso


def test_classify_rows() -> None:
    """远端行分类。"""
    c = classify_cpa_row({"email": "x@y.com", "status": "ok"})
    assert c["classification"] == "healthy"
    g = classify_g2a_account({"email": "x@y.com", "status": "reauth"})
    assert g["classification"] == "reauth"
