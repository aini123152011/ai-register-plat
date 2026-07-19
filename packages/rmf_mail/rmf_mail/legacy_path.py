"""定位含 moemail.py 的目录（优先 vendor）。"""

from __future__ import annotations

import sys
from pathlib import Path


def ensure_moemail_importable() -> Path:
    """将含 moemail.py 的目录加入 sys.path。"""
    here = Path(__file__).resolve()
    register_machine = here.parents[3]
    candidates = [
        register_machine / "vendor",
        register_machine,
        here.parents[4],
        Path.cwd() / "vendor",
        Path.cwd(),
        Path.cwd().parent,
    ]
    for root in candidates:
        if (root / "moemail.py").is_file():
            s = str(root)
            if s not in sys.path:
                sys.path.insert(0, s)
            return root
    raise RuntimeError(
        "未找到 moemail.py。请确认 register-machine/vendor/moemail.py 存在，"
        "或将 RMF_MAIL_MODE 设为 fake。"
    )