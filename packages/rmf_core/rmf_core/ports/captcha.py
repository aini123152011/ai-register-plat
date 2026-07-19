"""验证码求解端口。

Provider 只依赖本协议，不关心 inline / fleet / 远程厂商。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

CaptchaKind = Literal["turnstile", "recaptcha_v2", "hcaptcha"]


@dataclass(frozen=True)
class CaptchaChallenge:
    """一次验证码挑战描述。"""

    kind: CaptchaKind
    website_url: str
    website_key: str
    proxy: str | None = None
    action: str | None = None
    cdata: str | None = None
    metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class CaptchaToken:
    """求解成功后的令牌。"""

    token: str
    backend_id: str
    elapsed_ms: int
    raw: dict[str, Any] | None = None


@dataclass(frozen=True)
class CaptchaHealth:
    """后端健康摘要。"""

    backend_id: str
    ok: bool
    inflight: int = 0
    message: str = ""
    latency_ms: float | None = None


class CaptchaSolver(Protocol):
    """验证码求解器端口。"""

    id: str

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """求解挑战并返回 token。"""
        ...

    async def health(self) -> CaptchaHealth:
        """探测后端是否可用。"""
        ...
