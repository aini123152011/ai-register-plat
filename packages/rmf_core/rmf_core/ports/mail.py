"""邮箱端口。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Inbox:
    """临时邮箱句柄。"""

    address: str
    inbox_id: str
    meta: dict[str, Any] = field(default_factory=dict)


class MailProvider(Protocol):
    """临时邮箱/收信端口。"""

    async def create_inbox(self, **kwargs: Any) -> Inbox:
        """创建收件箱。"""
        ...

    async def wait_code(
        self,
        inbox: Inbox,
        *,
        pattern: str = r"\d{4,8}",
        timeout: float = 120.0,
    ) -> str:
        """等待并提取验证码。"""
        ...

    async def close(self, inbox: Inbox) -> None:
        """释放收件箱资源。"""
        ...
