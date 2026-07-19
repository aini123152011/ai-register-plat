"""``rmf-captcha`` 命令行入口。"""

from __future__ import annotations

import argparse
import os
import runpy
import sys
from pathlib import Path


def find_solver_dir() -> Path:
    """定位 vendored turnstile-solver 目录。"""
    here = Path(__file__).resolve()
    register_machine = here.parents[3]
    candidates = [
        register_machine / "vendor" / "turnstile-solver",
        register_machine.parent / "turnstile-solver",
        Path.cwd() / "vendor" / "turnstile-solver",
        Path.cwd() / "turnstile-solver",
    ]
    for c in candidates:
        if (c / "api_solver.py").is_file():
            return c
    raise FileNotFoundError(
        "未找到 turnstile-solver/api_solver.py（期望 register-machine/vendor/turnstile-solver）"
    )


def main(argv: list[str] | None = None) -> None:
    """启动本地盾机。"""
    parser = argparse.ArgumentParser(description="启动 RMF 本地 Turnstile 求解器")
    parser.add_argument("--host", default=os.getenv("TURNSTILE_HOST", "0.0.0.0"))
    parser.add_argument("--port", default=os.getenv("TURNSTILE_PORT", "5072"))
    parser.add_argument("--thread", type=int, default=int(os.getenv("TURNSTILE_THREAD", "1")))
    parser.add_argument(
        "--browser_type",
        default=os.getenv("TURNSTILE_BROWSER_TYPE", "camoufox"),
    )
    parser.add_argument("--debug", action="store_true", default=True)
    parser.add_argument("--no-headless", action="store_true")
    args, unknown = parser.parse_known_args(argv)

    solver_dir = find_solver_dir()
    os.chdir(solver_dir)
    sys.path.insert(0, str(solver_dir))

    # 组装 argv 给 api_solver.parse_args
    sys.argv = [
        "api_solver.py",
        "--browser_type",
        args.browser_type,
        "--thread",
        str(args.thread),
        "--host",
        args.host,
        "--port",
        str(args.port),
    ]
    if args.debug:
        sys.argv.append("--debug")
    if args.no_headless:
        sys.argv.append("--no-headless")
    sys.argv.extend(unknown)

    os.environ.setdefault("TURNSTILE_LAZY", "1")
    os.environ.setdefault("PYTHONUTF8", "1")
    runpy.run_path(str(solver_dir / "api_solver.py"), run_name="__main__")


if __name__ == "__main__":
    main()
