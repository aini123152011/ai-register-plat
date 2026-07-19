# -*- coding: utf-8 -*-
"""Restart local turnstile solver and test xAI turnstile solve."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"E:\LinuxDo\Cracker")
SOLVER_DIR = ROOT / "turnstile-solver"
DATA = ROOT / "register-machine" / "data"
LOG = DATA / "solver.log"
ERR = DATA / "solver.err.log"
PID_FILE = DATA / "solver.pid"
BASE = "http://127.0.0.1:5072"


def kill_port_5072() -> None:
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, errors="ignore")
    except Exception:
        return
    pids = set()
    for line in out.splitlines():
        if ":5072" in line and "LISTENING" in line:
            parts = line.split()
            if parts:
                pids.add(parts[-1])
    for pid in pids:
        if pid.isdigit() and pid != "0":
            subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
            print("killed", pid)
    time.sleep(1.5)


def start_solver() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "TURNSTILE_LAZY": "1",
            "TURNSTILE_IDLE_SEC": "300",
            "HTTP_PROXY": "http://127.0.0.1:10808",
            "HTTPS_PROXY": "http://127.0.0.1:10808",
            "http_proxy": "http://127.0.0.1:10808",
            "https_proxy": "http://127.0.0.1:10808",
        }
    )
    for f in (LOG, ERR):
        if f.exists():
            f.unlink()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-X",
            "utf8",
            "api_solver.py",
            "--browser_type",
            "camoufox",
            "--thread",
            "1",
            "--host",
            "127.0.0.1",
            "--port",
            "5072",
            "--debug",
        ],
        cwd=str(SOLVER_DIR),
        env=env,
        stdout=open(LOG, "w", encoding="utf-8", errors="replace"),
        stderr=open(ERR, "w", encoding="utf-8", errors="replace"),
    )
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    print("solver_pid", proc.pid)
    for i in range(30):
        time.sleep(1)
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=2) as r:
                if r.status == 200:
                    print("solver ready", i + 1)
                    return proc.pid
        except Exception:
            pass
    print("solver not ready")
    if ERR.exists():
        print(ERR.read_text(encoding="utf-8", errors="replace")[-1500:])
    return proc.pid


def post_json(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def test_solve() -> None:
    sitekey = "0x4AAAAAAAhr9JGVDZbrZOo0"
    url = "https://accounts.x.ai/sign-up?redirect=grok-com"
    create = post_json(
        "/createTask",
        {
            "clientKey": "local",
            "task": {
                "type": "TurnstileTaskProxyless",
                "websiteURL": url,
                "websiteKey": sitekey,
            },
        },
    )
    print("create", create)
    tid = create.get("taskId")
    if not tid:
        raise SystemExit("no taskId")
    deadline = time.time() + 150
    while time.time() < deadline:
        res = post_json("/getTaskResult", {"clientKey": "local", "taskId": tid})
        err = res.get("errorCode")
        status = res.get("status")
        sol = res.get("solution") or {}
        val = res.get("value")
        print(
            "poll",
            {
                "errorId": res.get("errorId"),
                "errorCode": err,
                "status": status,
                "value": (str(val)[:30] if val else None),
                "token_prefix": (str(sol.get("token"))[:30] if sol.get("token") else None),
            },
        )
        if err and err != "0":
            print("FAIL", res)
            break
        token = sol.get("token") or (val if val and val != "CAPTCHA_FAIL" else None)
        if status == "ready" and token:
            print("SUCCESS token_len", len(str(token)))
            break
        if val == "CAPTCHA_FAIL" or err == "ERROR_CAPTCHA_UNSOLVABLE":
            print("UNSOLVABLE detail", res)
            break
        time.sleep(2)
    else:
        print("TIMEOUT")
    if LOG.exists():
        print("--- solver log tail ---")
        print("\n".join(LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]))


if __name__ == "__main__":
    kill_port_5072()
    start_solver()
    test_solve()
