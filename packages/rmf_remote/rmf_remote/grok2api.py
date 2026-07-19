"""Grok2API：登录、auth 文件批量导入。"""

from __future__ import annotations

import json
import time
from typing import Any

from rmf_remote.export_auth import accounts_to_auth_parts
from rmf_remote.http_util import http_json, normalize_origin


def normalize_grok2api_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    """规范化 Grok2API 配置。"""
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
        "username": str(src.get("username") or ""),
        "password": str(src.get("password") or ""),
        "limit": limit,
        "auto_upload_after_register": bool(src.get("auto_upload_after_register")),
    }


def grok2api_login(base_url: str, username: str, password: str) -> str:
    """管理员登录，返回 accessToken。"""
    base = normalize_origin(base_url)
    body = json.dumps({"username": username, "password": password}).encode()
    status, payload = http_json(
        "POST",
        base.rstrip("/") + "/api/admin/v1/auth/login",
        headers={"Content-Type": "application/json"},
        body=body,
        timeout=30.0,
    )
    if status >= 400:
        raise RuntimeError(f"Grok2API 登录失败 HTTP {status}: {payload!r}"[:400])
    if not isinstance(payload, dict):
        raise RuntimeError("Grok2API 登录响应非 JSON 对象")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    tokens = data.get("tokens") if isinstance(data, dict) else None
    token = None
    if isinstance(tokens, dict):
        token = tokens.get("accessToken") or tokens.get("access_token")
    if not token and isinstance(data, dict):
        token = data.get("accessToken") or data.get("token")
    if not token:
        raise RuntimeError(f"Grok2API 登录未返回 token: {payload!r}"[:300])
    return str(token)


def test_grok2api_login(config: dict[str, Any]) -> dict[str, Any]:
    """测试登录。"""
    cfg = normalize_grok2api_config(config)
    if not cfg["base_url"] or not cfg["username"] or not cfg["password"]:
        raise ValueError("Grok2API base_url / username / password 必填")
    token = grok2api_login(cfg["base_url"], cfg["username"], cfg["password"])
    return {
        "ok": True,
        "base_url": cfg["base_url"],
        "username": cfg["username"],
        "token_prefix": token[:12] + "...",
    }


def upload_grok2api_accounts(
    config: dict[str, Any],
    accounts: list[dict[str, Any]],
    *,
    access_token: str | None = None,
) -> dict[str, Any]:
    """multipart 上传 auth 文件到 Grok2API import 接口。"""
    cfg = normalize_grok2api_config(config)
    if not cfg["base_url"]:
        raise ValueError("Grok2API 地址不能为空")
    parts, skipped = accounts_to_auth_parts(accounts)
    if not parts:
        return {
            "ok": False,
            "error": "没有可上传的凭证",
            "files": 0,
            "uploaded": 0,
            "skipped": skipped,
        }
    token = (access_token or "").strip() or grok2api_login(
        cfg["base_url"], cfg["username"], cfg["password"]
    )
    boundary = f"----rmf-g2a-{int(time.time())}"
    chunks: list[bytes] = []
    for filename, payload in parts:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
                "Content-Type: application/json\r\n\r\n"
            ).encode()
            + payload
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    url = cfg["base_url"].rstrip("/") + "/api/admin/v1/accounts/import"
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    status, resp = http_json("POST", url, headers=headers, body=body, timeout=90.0)
    ok = status < 400
    return {
        "ok": ok,
        "base_url": cfg["base_url"],
        "files": len(parts),
        "uploaded": len(parts) if ok else 0,
        "http_status": status,
        "skipped": skipped,
        "response": resp if not isinstance(resp, str) else resp[:800],
    }
