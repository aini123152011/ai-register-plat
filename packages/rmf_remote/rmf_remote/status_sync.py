"""远端状态拉取并写回本地 remote_status 字段。"""

from __future__ import annotations

import json
from typing import Any

from rmf_remote.cpa import normalize_cpa_config
from rmf_remote.grok2api import grok2api_login, normalize_grok2api_config
from rmf_remote.http_util import http_json


def classify_cpa_row(row: dict[str, Any]) -> dict[str, Any]:
    """将 CPA grok-inspection 行归类为通用状态。"""
    email = str(
        row.get("email")
        or row.get("account")
        or row.get("user")
        or row.get("username")
        or ""
    ).strip().lower()
    http_status = row.get("http_status") or row.get("status_code") or row.get("code")
    try:
        http_status = int(http_status) if http_status is not None else None
    except (TypeError, ValueError):
        http_status = None
    raw_status = str(row.get("status") or row.get("state") or row.get("result") or "").lower()
    action = str(row.get("action") or row.get("suggested_action") or "unknown").lower()
    ok_flag = row.get("ok")
    if ok_flag is True or raw_status in {"ok", "healthy", "active", "success", "pass"}:
        classification = "healthy"
        action = action if action != "unknown" else "keep"
    elif raw_status in {"reauth", "need_relogin", "relogin", "unauthorized"} or http_status in {
        401,
        403,
    }:
        classification = "reauth"
        action = "relogin"
    elif raw_status in {"disabled", "banned", "dead"}:
        classification = "disabled"
        action = "disable"
    elif raw_status in {"waiting", "pending", "queued"}:
        classification = "waiting"
        action = "wait"
    else:
        classification = "problem" if (http_status and http_status >= 400) else "unknown"
        if action == "unknown" and classification == "problem":
            action = "review"
    return {
        "email": email,
        "classification": classification,
        "action": action,
        "http_status": http_status,
        "raw_status": raw_status,
        "message": str(row.get("message") or row.get("error") or row.get("detail") or "")[:300],
    }


def fetch_cpa_status(config: dict[str, Any], *, include_results: bool = True) -> dict[str, Any]:
    """拉取 CPA grok-inspection 状态。"""
    cfg = normalize_cpa_config(config)
    if not cfg["base_url"] or not cfg["management_key"]:
        raise ValueError("CPA 未配置完整")
    flag = "1" if include_results else "0"
    url = (
        cfg["base_url"].rstrip("/")
        + f"/v0/management/plugins/grok-inspection/status?include_results={flag}"
    )
    headers = {
        "Accept": "application/json",
        "Authorization": "Bearer " + cfg["management_key"].strip(),
    }
    status, payload = http_json("GET", url, headers=headers, timeout=60.0)
    if status in {401, 403}:
        raise RuntimeError(f"CPA 鉴权失败 HTTP {status}")
    if status >= 400:
        raise RuntimeError(f"CPA 状态拉取失败 HTTP {status}: {payload!r}"[:400])
    if not isinstance(payload, dict):
        raise RuntimeError("CPA 状态非 JSON 对象")
    return payload


def sync_cpa_remote_status(
    config: dict[str, Any],
    *,
    mode: str = "problems",
) -> dict[str, Any]:
    """同步 CPA 远端状态，返回分类后的行（供 store 写回）。"""
    mode_norm = "full" if str(mode).lower() in {"full", "all", "mirror"} else "problems"
    payload = fetch_cpa_status(config, include_results=True)
    raw_results = payload.get("results") or payload.get("items") or []
    if not isinstance(raw_results, list):
        raw_results = []
    rows: list[dict[str, Any]] = []
    skipped_healthy = 0
    for row in raw_results:
        if not isinstance(row, dict):
            continue
        c = classify_cpa_row(row)
        if not c.get("email"):
            continue
        if mode_norm == "problems" and c["classification"] == "healthy":
            skipped_healthy += 1
            continue
        rows.append({**row, **c, "provider": "cpa"})
    return {
        "ok": True,
        "backend": "cpa",
        "mode": mode_norm,
        "total_remote": int(payload.get("total") or len(raw_results) or 0),
        "written": len(rows),
        "skipped_healthy": skipped_healthy,
        "rows": rows,
        "raw_summary": {
            "done": payload.get("done"),
            "running": payload.get("running"),
            "finished_at": payload.get("finished_at"),
        },
    }


def classify_g2a_account(row: dict[str, Any]) -> dict[str, Any]:
    """粗分 Grok2API 账号状态。"""
    email = str(
        row.get("email") or row.get("account") or row.get("username") or ""
    ).strip().lower()
    status = str(row.get("status") or row.get("state") or "").lower()
    enabled = row.get("enabled")
    if enabled is False or status in {"disabled", "banned"}:
        classification, action = "disabled", "disable"
    elif status in {"reauth", "need_login", "invalid", "expired"}:
        classification, action = "reauth", "relogin"
    elif status in {"active", "ok", "healthy", "normal", ""} and enabled is not False:
        classification, action = "healthy", "keep"
    else:
        classification, action = "unknown", "review"
    return {
        "email": email,
        "classification": classification,
        "action": action,
        "http_status": row.get("http_status"),
        "raw_status": status,
        "message": str(row.get("message") or row.get("error") or "")[:300],
        "provider": "grok2api",
    }


def sync_grok2api_remote_status(
    config: dict[str, Any],
    *,
    mode: str = "problems",
    page_size: int = 200,
) -> dict[str, Any]:
    """尽量拉取 Grok2API 账号列表并分类。

    兼容几种常见 admin list 路径；均失败则返回明确错误。
    """
    cfg = normalize_grok2api_config(config)
    if not cfg["base_url"] or not cfg["username"] or not cfg["password"]:
        raise ValueError("Grok2API 未配置完整")
    token = grok2api_login(cfg["base_url"], cfg["username"], cfg["password"])
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    }
    base = cfg["base_url"].rstrip("/")
    candidates = [
        f"/api/admin/v1/accounts?page=1&pageSize={int(page_size)}",
        f"/api/admin/v1/accounts?page=1&limit={int(page_size)}",
        "/api/admin/v1/accounts",
    ]
    last_err = ""
    items: list[Any] = []
    used = ""
    for path in candidates:
        status, payload = http_json("GET", base + path, headers=headers, timeout=45.0)
        if status >= 400:
            last_err = f"{path} HTTP {status}"
            continue
        used = path
        if isinstance(payload, list):
            items = payload
            break
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, list):
                items = data
                break
            if isinstance(data, dict):
                for k in ("items", "list", "accounts", "rows", "records"):
                    if isinstance(data.get(k), list):
                        items = data[k]
                        break
                if items:
                    break
            for k in ("items", "list", "accounts", "rows"):
                if isinstance(payload.get(k), list):
                    items = payload[k]
                    break
            if items:
                break
        last_err = f"{path} 无法解析列表"
    if not used and not items:
        raise RuntimeError(f"Grok2API 账号列表拉取失败: {last_err}")

    mode_norm = "full" if str(mode).lower() in {"full", "all", "mirror"} else "problems"
    rows: list[dict[str, Any]] = []
    skipped_healthy = 0
    for row in items:
        if not isinstance(row, dict):
            continue
        c = classify_g2a_account(row)
        if not c.get("email"):
            continue
        if mode_norm == "problems" and c["classification"] == "healthy":
            skipped_healthy += 1
            continue
        rows.append({**row, **c})
    return {
        "ok": True,
        "backend": "grok2api",
        "mode": mode_norm,
        "path": used,
        "total_remote": len(items),
        "written": len(rows),
        "skipped_healthy": skipped_healthy,
        "rows": rows,
    }


def sync_remote_status(
    *,
    backend: str,
    cpa_config: dict[str, Any] | None = None,
    grok2api_config: dict[str, Any] | None = None,
    mode: str = "problems",
) -> dict[str, Any]:
    """按 backend 分发远端同步。"""
    b = (backend or "none").strip().lower()
    if b == "cpa":
        return sync_cpa_remote_status(cpa_config or {}, mode=mode)
    if b in {"grok2api", "g2a"}:
        return sync_grok2api_remote_status(grok2api_config or {}, mode=mode)
    raise ValueError("backend 需为 cpa 或 grok2api")
