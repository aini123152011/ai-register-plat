"""静态代理列表池。"""

from __future__ import annotations

import itertools
import random
import uuid
from typing import Literal

from rmf_core.ports.proxy import ProxyLease


class StaticProxyPool:
    """从固定列表轮询或随机取代理。"""

    def __init__(
        self,
        urls: list[str],
        *,
        strategy: Literal["round_robin", "random"] = "round_robin",
    ) -> None:
        """初始化。

        参数:
            urls: 代理 URL 列表（空则直连）。
            strategy: round_robin 或 random。
        """
        self.urls = [u.strip() for u in urls if u and u.strip()]
        self.strategy = strategy
        self._cycle = itertools.cycle(self.urls) if self.urls else None
        self._bad: set[str] = set()

    async def acquire(self, *, sticky_key: str | None = None) -> ProxyLease:
        """获取代理；无配置时返回空 proxy_url（直连）。"""
        if not self.urls:
            return ProxyLease(proxy_url="", lease_id=uuid.uuid4().hex, meta={"mode": "direct"})

        # sticky：同一 key 哈希固定下标
        if sticky_key and self.urls:
            idx = sum(ord(c) for c in sticky_key) % len(self.urls)
            url = self.urls[idx]
        elif self.strategy == "random":
            url = random.choice(self.urls)
        else:
            assert self._cycle is not None
            url = next(self._cycle)

        if url in self._bad and len(self._bad) < len(self.urls):
            # 简单跳过已知坏代理
            for _ in range(len(self.urls)):
                if self.strategy == "random":
                    url = random.choice(self.urls)
                else:
                    assert self._cycle is not None
                    url = next(self._cycle)
                if url not in self._bad:
                    break

        return ProxyLease(
            proxy_url=url,
            lease_id=uuid.uuid4().hex,
            meta={"strategy": self.strategy, "sticky_key": sticky_key},
        )

    async def report(self, lease: ProxyLease, *, ok: bool, reason: str = "") -> None:
        """反馈结果：失败则标记 bad。"""
        _ = reason
        url = (lease.proxy_url or "").strip()
        if not url:
            return
        if ok:
            self._bad.discard(url)
        else:
            self._bad.add(url)
