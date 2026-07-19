"""管理员鉴权：密码哈希 + 签名 Session Cookie。

Phase 3：默认开启；未配置 bootstrap 密码时仅允许本机开发关闭鉴权。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from typing import Any


def hash_password(password: str, *, salt: str | None = None) -> str:
    """使用 PBKDF2-HMAC-SHA256 哈希密码。

    返回格式: ``pbkdf2_sha256$iterations$salt$hash``（均 hex/urlsafe）。
    """
    if not password:
        raise ValueError("密码不能为空")
    salt_b = secrets.token_bytes(16) if not salt else bytes.fromhex(salt)
    iterations = 200_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_b, iterations)
    return f"pbkdf2_sha256${iterations}${salt_b.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """校验密码与存储哈希。"""
    try:
        algo, iters_s, salt_hex, hash_hex = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iters_s)
        salt_b = bytes.fromhex(salt_hex)
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt_b, iterations
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


@dataclass
class SessionManager:
    """基于 HMAC 的无状态 session token。"""

    secret: str
    ttl_sec: int = 86400 * 7
    cookie_name: str = "rmf_session"

    def issue(self, subject: str = "admin") -> str:
        """签发 session token。"""
        now = int(time.time())
        payload = {
            "sub": subject,
            "iat": now,
            "exp": now + int(self.ttl_sec),
            "nonce": secrets.token_hex(8),
        }
        body = urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ).decode("ascii").rstrip("=")
        sig = hmac.new(
            self.secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        return f"{body}.{sig}"

    def verify(self, token: str | None) -> dict[str, Any] | None:
        """校验 token，成功返回 payload，失败返回 None。"""
        if not token or "." not in token:
            return None
        body, sig = token.rsplit(".", 1)
        expect = hmac.new(
            self.secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expect, sig):
            return None
        pad = "=" * (-len(body) % 4)
        try:
            payload = json.loads(urlsafe_b64decode(body + pad).decode("utf-8"))
        except Exception:
            return None
        if int(payload.get("exp") or 0) < int(time.time()):
            return None
        return payload
