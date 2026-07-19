"""敏感字段加解密（Fernet）。

密钥来自环境变量 ``RMF_SECRETS_KEY``（urlsafe base64 32 字节）。
未配置时使用进程内派生的开发密钥（仅 dev，数据换机不可解密）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any


def _load_fernet():
    """延迟导入 cryptography，避免硬依赖时给出清晰错误。"""
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "需要安装 cryptography：pip install cryptography"
        ) from e
    return Fernet, InvalidToken


def resolve_fernet_key(explicit: str | None = None) -> bytes:
    """解析 Fernet 密钥字节。

    优先 ``explicit`` / ``RMF_SECRETS_KEY``；
    否则用固定 dev 材料派生（并带 rmf-dev 前缀可识别）。
    """
    raw = (explicit or os.environ.get("RMF_SECRETS_KEY") or "").strip()
    if raw:
        # 允许直接传 urlsafe base64，或任意口令（派生）
        try:
            # 验证是否为合法 Fernet key
            key = raw.encode("ascii") if not isinstance(raw, bytes) else raw
            if len(base64.urlsafe_b64decode(key)) == 32:
                return key if isinstance(key, bytes) else raw.encode("ascii")
        except Exception:
            pass
        digest = hashlib.sha256(raw.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)

    # 开发回落：稳定但非生产
    digest = hashlib.sha256(b"rmf-dev-insecure-default-key").digest()
    return base64.urlsafe_b64encode(digest)


class SecretBox:
    """JSON 对象加密封装。"""

    def __init__(self, key: str | bytes | None = None) -> None:
        """初始化。

        参数:
            key: Fernet key 或口令；None 则走环境/开发默认。
        """
        Fernet, _ = _load_fernet()
        if isinstance(key, bytes):
            self._fernet = Fernet(key)
        else:
            self._fernet = Fernet(resolve_fernet_key(key))

    def encrypt_dict(self, data: dict[str, Any] | None) -> str:
        """加密字典为 token 字符串；空 dict 返回空串。"""
        if not data:
            return ""
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        return self._fernet.encrypt(payload).decode("ascii")

    def decrypt_dict(self, token: str | None) -> dict[str, Any]:
        """解密 token；空/失败返回 {}。"""
        if not token:
            return {}
        Fernet, InvalidToken = _load_fernet()
        try:
            raw = self._fernet.decrypt(token.encode("ascii"))
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except (InvalidToken, ValueError, json.JSONDecodeError):
            return {}
