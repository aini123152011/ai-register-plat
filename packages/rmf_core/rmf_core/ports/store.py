"""任务与账号存储端口。"""

from __future__ import annotations

from typing import Any, Protocol

from rmf_core.models import Job, JobEvent, JobSpec


class JobStore(Protocol):
    """任务持久化端口。"""

    async def enqueue(self, spec: JobSpec) -> Job:
        """入队新任务；若幂等键已存在则返回原任务。"""
        ...

    async def get_job(self, job_id: str) -> Job | None:
        """按 ID 查询任务。"""
        ...

    async def list_jobs(
        self,
        *,
        status: str | None = None,
        provider_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        """按时间倒序列出任务。"""
        ...

    async def claim_next_job(self, worker_id: str) -> Job | None:
        """原子抢占一条 queued 任务，返回 None 表示队列空。"""
        ...

    async def update_stage(self, job_id: str, stage: str, message: str = "") -> None:
        """更新当前阶段与消息。"""
        ...

    async def append_event(
        self,
        job_id: str,
        *,
        stage: str,
        message: str,
        level: str = "info",
        data: dict[str, Any] | None = None,
    ) -> JobEvent:
        """追加任务事件。"""
        ...

    async def list_events(self, job_id: str) -> list[JobEvent]:
        """列出任务事件（按时间升序）。"""
        ...

    async def complete(self, job_id: str, result: dict[str, Any], message: str = "") -> None:
        """标记任务成功。"""
        ...

    async def fail(
        self,
        job_id: str,
        *,
        error_code: str,
        message: str,
        stage: str | None = None,
    ) -> None:
        """标记任务失败。"""
        ...

    async def cancel(self, job_id: str, message: str = "已取消") -> None:
        """标记任务取消。"""
        ...

    async def request_cancel(self, job_id: str) -> None:
        """请求协作式取消（running 任务应轮询该标志）。"""
        ...

    async def is_cancel_requested(self, job_id: str) -> bool:
        """是否已请求取消。"""
        ...


class AccountStore(Protocol):
    """账号持久化端口。"""

    async def upsert_account(
        self,
        *,
        provider_id: str,
        email: str,
        status: str,
        profile: dict[str, Any] | None = None,
        secrets: dict[str, Any] | None = None,
    ) -> str:
        """创建或更新账号，返回 account id。

        secrets 由实现方加密落库，调用方传入明文 dict。
        """
        ...

    async def get_account(
        self,
        account_id: str,
        *,
        include_secrets: bool = False,
    ) -> dict[str, Any] | None:
        """按 id 查询账号；默认不解密 secrets。"""
        ...

    async def list_accounts(
        self,
        *,
        provider_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """列表账号（不含 secrets 明文）。"""
        ...
