"""CPA 平台：配置规范化、连通测试、auth 文件上传。"""

from __future__ import annotations

import time
from typing import Any

from rmf_remote.export_auth import accounts_to_auth_parts
from rmf_remote.http_util import http_json, normalize_origin


def normalize_cpa_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    """规范化 CPA 配置。"""
    src = dict(raw or {})
    base = str(src.get("base_url") or "").strip()
    if base:
        base = normalize_origin(base)
    try:
        limit = max(1, min(5000, int(src.get("limit") or 1000)))
    except (TypeError, ValueError):
        limit = 1000
    return {
        "base_url": base,
        "management_key": str(src.get("management_key") or ""),
        "limit": limit,
        "auto_upload_after_register": bool(src.get("auto_upload_after_register")),
    }


def test_cpa(config: dict[str, Any]) -> dict[str, Any]:
    """探测 CPA grok-inspection 状态接口。"""
    cfg = normalize_cpa_config(config)
    if not cfg["base_url"]:
        raise ValueError("CPA 地址不能为空")
    if not cfg["management_key"]:
        raise ValueError("CPA 管理密钥不能为空")
    url = (
        cfg["base_url"].rstrip("/")
        + "/v0/management/plugins/grok-inspection/status?include_results=false"
    )
    headers = {"Authorization": "Bearer " + cfg["management_key"].strip()}
    status, payload = http_json("GET", url, headers=headers, timeout=30.0)
    if status == 401 or status == 403:
        raise RuntimeError(f"CPA 鉴权失败 HTTP {status}，请检查 management key")
    if status >= 400:
        raise RuntimeError(f"CPA 探测失败 HTTP {status}: {payload!r}"[:400])
    data = payload if isinstance(payload, dict) else {"raw": payload}
    return {
        "ok": True,
        "base_url": cfg["base_url"],
        "plugin": "grok-inspection",
        "done": data.get("done"),
        "total": data.get("total"),
        "running": data.get("running"),
        "http_status": status,
    }


def _upload_one(
    filename: str,
    payload: bytes,
    cfg: dict[str, Any],
    *,
    timeout: float = 45.0,
) -> dict[str, Any]:
    """上传单个 auth 文件到 CPA。"""
    endpoint = cfg["base_url"].rstrip("/") + "/v0/management/auth-files"
    boundary = f"----rmf-cpa-{int(time.time() * 1000)}"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            ).encode(),
            b"Content-Type: application/json\r\n\r\n",
            payload,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    headers = {
        "Authorization": "Bearer " + cfg["management_key"].strip(),
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    status, resp = http_json("POST", endpoint, headers=headers, body=body, timeout=timeout)
    ok = status < 400
    return {
        "ok": ok,
        "filename": filename,
        "http_status": status,
        "response": resp if not isinstance(resp, str) else resp[:500],
    }


def upload_cpa_accounts(
    config: dict[str, Any],
    accounts: list[dict[str, Any]],
) -> dict[str, Any]:
    """上传账号 auth 到 CPA。

    参数:
        config: CPA 配置。
        accounts: 含 secrets 的账号字典列表。
    """
    cfg = normalize_cpa_config(config)
    if not cfg["base_url"] or not cfg["management_key"]:
        raise ValueError("CPA base_url / management_key 必填")
    parts, skipped = accounts_to_auth_parts(accounts)
    if not parts:
        return {
            "ok": False,
            "error": "没有可上传的凭证",
            "files": 0,
            "uploaded": 0,
            "skipped": skipped,
        }
    results = [_upload_one(name, data, cfg) for name, data in parts]
    ok_n = sum(1 for r in results if r.get("ok"))
    return {
        "ok": ok_n == len(results) and ok_n > 0,
        "base_url": cfg["base_url"],
        "files": len(parts),
        "uploaded": ok_n,
        "failed": len(results) - ok_n,
        "skipped": skipped,
        "results": results[:50],
    }
