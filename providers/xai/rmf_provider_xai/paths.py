"""路径注入：优先 monorepo vendor，其次上级 Cracker。"""

from __future__ import annotations

import sys
from pathlib import Path

_DONE = False


def _candidates() -> list[Path]:
    """生成可能的依赖根目录列表。"""
    here = Path(__file__).resolve()
    register_machine = here.parents[3]
    cracker_root = here.parents[4]
    return [
        register_machine / "vendor",
        register_machine,
        cracker_root,
        Path.cwd() / "vendor",
        Path.cwd(),
        Path.cwd().parent,
    ]


def ensure_legacy_imports() -> dict[str, Path]:
    """注入协议与 SSO 转换脚本所在目录。

    返回:
        含 auth_root 与 vendor_root 的路径字典。
    """
    global _DONE
    auth_root: Path | None = None
    vendor_root: Path | None = None

    for root in _candidates():
        auth = root / "grok-build-auth"
        if (auth / "xconsole_client").is_dir():
            auth_root = auth
            vendor_root = root
            break

    if auth_root is None or vendor_root is None:
        raise RuntimeError(
            "未找到 grok-build-auth。请确认 register-machine/vendor/grok-build-auth 存在。"
        )

    for p in (str(auth_root), str(vendor_root)):
        if p not in sys.path:
            sys.path.insert(0, p)

    _DONE = True
    return {"auth_root": auth_root, "vendor_root": vendor_root, "cracker_root": vendor_root}