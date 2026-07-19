"""从 RMF 账号 secrets 组装 auth.json 字节（Grok2API / CPA 通用）。"""

from __future__ import annotations

import json
import re
import time
from typing import Any


def build_auth_json_bytes(
    *,
    access_token: str,
    refresh_token: str = "",
    email: str = "",
    sso: str = "",
    password: str = "",
    auth_key: str = "",
    expires_at: str = "",
    oidc_issuer: str = "https://auth.x.ai",
    oidc_client_id: str = "b1a00492-073a-47ea-816f-4c329264a828",
) -> tuple[str, bytes]:
    """组装单账号 auth.json。

    返回:
        (文件名建议, JSON 字节)
    """
    access = (access_token or "").strip()
    if not access and sso:
        # 仅有 SSO 时仍导出，远端可能只吃部分字段；优先真实 access
        access = sso
    if not access:
        raise ValueError(f"账号 {email or '?'} 缺少 access_token/sso")

    key = (auth_key or "").strip() or f"{oidc_issuer}::{oidc_client_id}"
    entry: dict[str, Any] = {
        "key": access,
        "auth_mode": "oidc",
        "email": email or "",
        "refresh_token": refresh_token or "",
        "expires_at": expires_at or "",
        "oidc_issuer": oidc_issuer,
        "oidc_client_id": oidc_client_id,
    }
    if sso:
        entry["sso"] = sso
    if password:
        entry["registration_password"] = password

    payload = {key: entry}
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    safe_email = re.sub(r"[^a-zA-Z0-9._@+-]+", "_", email or "account")[:80]
    filename = f"auth_{safe_email}_{int(time.time())}.json"
    return filename, raw


def accounts_to_auth_parts(
    accounts: list[dict[str, Any]],
) -> tuple[list[tuple[str, bytes]], list[dict[str, str]]]:
    """把账号列表（含 secrets）转为 multipart 零件。

    返回:
        (成功零件列表, 跳过原因列表)
    """
    parts: list[tuple[str, bytes]] = []
    skipped: list[dict[str, str]] = []
    for acc in accounts:
        email = str(acc.get("email") or "").strip().lower()
        secrets = acc.get("secrets") if isinstance(acc.get("secrets"), dict) else {}
        if not secrets:
            skipped.append({"email": email, "reason": "无 secrets"})
            continue
        access = str(
            secrets.get("access_token")
            or secrets.get("key")
            or ""
        ).strip()
        refresh = str(secrets.get("refresh_token") or "").strip()
        sso = str(secrets.get("sso") or "").strip()
        password = str(secrets.get("password") or "").strip()
        auth_key = str(secrets.get("auth_key") or "").strip()
        try:
            name, data = build_auth_json_bytes(
                access_token=access,
                refresh_token=refresh,
                email=email,
                sso=sso,
                password=password,
                auth_key=auth_key,
            )
            parts.append((name, data))
        except Exception as e:  # noqa: BLE001
            skipped.append({"email": email, "reason": str(e)[:200]})
    return parts, skipped
