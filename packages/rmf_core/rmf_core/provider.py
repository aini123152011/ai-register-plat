"""Provider SPI 与任务上下文。

站点逻辑仅通过实现 RegisterProvider 接入，依赖一律从 JobContext 注入。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from rmf_core.models import RegisterResult
from rmf_core.ports.captcha import CaptchaSolver
from rmf_core.ports.mail import MailProvider
from rmf_core.ports.proxy import ProxyPool
from rmf_core.ports.store import AccountStore, JobStore


@dataclass
class JobContext:
    """单次任务执行上下文（依赖注入容器）。"""

    job_id: str
    provider_id: str
    input: dict[str, Any]
    captcha: CaptchaSolver
    mail: MailProvider
    proxy: ProxyPool
    jobs: JobStore
    accounts: AccountStore
    secrets: Mapping[str, str] = field(default_factory=dict)
    logger: Any = None

    async def progress(self, stage: str, message: str = "") -> None:
        """上报阶段进度：更新任务 stage 并写事件。"""
        await self.jobs.update_stage(self.job_id, stage, message)
        await self.jobs.append_event(
            self.job_id,
            stage=stage,
            message=message or stage,
            level="info",
        )

    def check_cancel(self) -> None:
        """同步占位：异步取消检查请用 check_cancel_async。"""
        return None

    async def check_cancel_async(self) -> None:
        """若已请求取消则抛出 CancellationError。"""
        from rmf_core.errors import CancellationError

        if await self.jobs.is_cancel_requested(self.job_id):
            raise CancellationError("任务已请求取消")


class RegisterProvider(Protocol):
    """站点注册机插件协议。"""

    id: str
    display_name: str
    capabilities: set[str]

    def input_schema(self) -> dict[str, Any]:
        """返回注册输入的 JSON Schema，供 Admin 动态表单。"""
        ...

    async def probe(self, ctx: JobContext) -> dict[str, Any]:
        """探测依赖与站点可达性，返回摘要字典。"""
        ...

    async def register(self, ctx: JobContext) -> RegisterResult:
        """执行完整注册流程。"""
        ...

    async def relogin(self, ctx: JobContext, account: dict[str, Any]) -> RegisterResult:
        """使用已有账号重新登录/刷新凭证。"""
        ...

    async def check_alive(self, ctx: JobContext, account: dict[str, Any]) -> dict[str, Any]:
        """测活，返回状态摘要。"""
        ...

    def export_profiles(self) -> list[str]:
        """支持的导出配置名列表。"""
        ...
