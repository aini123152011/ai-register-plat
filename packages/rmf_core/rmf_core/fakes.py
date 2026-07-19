"""测试与 Demo 用的端口假实现。

不发起真实网络请求，供 Phase 0 与单测使用。
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaToken
from rmf_core.ports.mail import Inbox
from rmf_core.ports.proxy import ProxyLease


class FakeCaptcha:
    """假验证码求解器：立即返回固定前缀 token。"""

    def __init__(self, backend_id: str = "fake") -> None:
        """初始化。

        参数:
            backend_id: 写入 CaptchaToken 的后端标识。
        """
        self.id = backend_id
        self._inflight = 0

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """返回演示用 token，不访问网络。"""
        self._inflight += 1
        started = time.perf_counter()
        try:
            token = f"fake-token-{challenge.kind}-{uuid.uuid4().hex[:8]}"
            elapsed = int((time.perf_counter() - started) * 1000)
            return CaptchaToken(
                token=token,
                backend_id=self.id,
                elapsed_ms=elapsed,
                raw={"website_url": challenge.website_url},
            )
        finally:
            self._inflight -= 1

    async def health(self) -> CaptchaHealth:
        """始终健康。"""
        return CaptchaHealth(backend_id=self.id, ok=True, inflight=self._inflight, message="ok")


class FakeMail:
    """假邮箱：创建固定格式地址并立即返回验证码。"""

    async def create_inbox(self, **kwargs: Any) -> Inbox:
        """创建演示收件箱。"""
        rid = uuid.uuid4().hex[:10]
        return Inbox(address=f"demo-{rid}@example.test", inbox_id=rid, meta=dict(kwargs))

    async def wait_code(
        self,
        inbox: Inbox,
        *,
        pattern: str = r"\d{4,8}",
        timeout: float = 120.0,
    ) -> str:
        """立即返回固定验证码。"""
        _ = (inbox, pattern, timeout)
        return "123456"

    async def close(self, inbox: Inbox) -> None:
        """无操作关闭。"""
        _ = inbox


class FakeProxy:
    """假代理池：返回直连占位。"""

    async def acquire(self, *, sticky_key: str | None = None) -> ProxyLease:
        """返回 direct 租约。"""
        return ProxyLease(
            proxy_url="",
            lease_id=uuid.uuid4().hex,
            meta={"sticky_key": sticky_key, "mode": "direct"},
        )

    async def report(self, lease: ProxyLease, *, ok: bool, reason: str = "") -> None:
        """忽略反馈。"""
        _ = (lease, ok, reason)
