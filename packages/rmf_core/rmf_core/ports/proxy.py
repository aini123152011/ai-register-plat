"""代理池端口。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ProxyLease:
    """一次代理租约。"""

    proxy_url: str
    lease_id: str
    meta: dict[str, Any] = field(default_factory=dict)


class ProxyPool(Protocol):
    """代理获取与质量反馈端口。"""

    async def acquire(self, *, sticky_key: str | None = None) -> ProxyLease:
        """获取一条代理；sticky_key 用于同任务粘性出口。"""
        ...

    async def report(self, lease: ProxyLease, *, ok: bool, reason: str = "") -> None:
        """反馈代理使用结果，供降权/隔离。"""
        ...
