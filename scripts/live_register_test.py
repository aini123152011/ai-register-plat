# -*- coding: utf-8 -*-
"""Submit live xAI register job and poll until done."""
from __future__ import annotations

import json
import time
import urllib.request

BASE = "http://127.0.0.1:8788/api/v1"


def req(method: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=60) as resp:
        return json.loads(resp.read().decode())


def main() -> None:
    # health
    h = req("GET", "/system/health")
    print("health", h)
    c = req("GET", "/system/captcha")
    print("captcha", c.get("mode"), c.get("ok"), c.get("message"))
    p = req("GET", "/system/proxy")
    print("proxy", p)
    m = req("GET", "/system/mail")
    print("mail", m.get("mode"), m.get("provider"), m.get("api_key_configured"))

    # CPA config
    req(
        "PUT",
        "/integrations/cpa",
        {
            "base_url": "http://192.241.181.91:8317",
            "management_key": "3b46837b6468f3f129f6a7f41df0cdd8feb04b95dbfdfc443b1869f5a7f6384a",
            "auto_upload_after_register": True,
        },
    )
    req("PUT", "/integrations/remote-backend", {"backend": "cpa"})
    print("cpa configured")

    job = req(
        "POST",
        "/jobs",
        {
            "provider": "xai",
            "type": "register",
            "input": {
                "dry_run": False,
                "proxy": "http://127.0.0.1:10808",
                "mail_timeout": 150,
            },
        },
    )
    jid = job["id"]
    print("job", jid)

    final = None
    for i in range(100):
        time.sleep(3)
        final = req("GET", f"/jobs/{jid}")
        print(
            f"t={i*3}s status={final.get('status')} stage={final.get('stage')} "
            f"msg={final.get('message')}"
        )
        if final.get("status") in {"succeeded", "failed", "cancelled"}:
            break

    print("FINAL", json.dumps({
        "status": final.get("status"),
        "error_code": final.get("error_code"),
        "message": final.get("message"),
        "result": final.get("result"),
    }, ensure_ascii=False, indent=2)[:2000])

    events = req("GET", f"/jobs/{jid}/events")
    print("--- events tail ---")
    for e in events[-15:]:
        print(f"{e.get('stage')}: {e.get('message')}")

    if final.get("status") == "succeeded":
        email = (final.get("result") or {}).get("email")
        print("email", email)
        if email:
            try:
                up = req(
                    "POST",
                    "/integrations/cpa/upload",
                    {"emails": [email], "limit": 5},
                )
                print("cpa_upload", json.dumps(up, ensure_ascii=False)[:800])
            except Exception as e:
                print("cpa_upload_err", e)


if __name__ == "__main__":
    main()
