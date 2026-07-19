"""领域模型与枚举。

任务、事件、账号状态等跨包共享结构定义于此，不依赖具体存储实现。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4


def utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(timezone.utc)


class JobStatus(StrEnum):
    """任务生命周期状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(StrEnum):
    """任务类型。"""

    REGISTER = "register"
    RELOGIN = "relogin"
    ALIVE = "alive"
    EXPORT = "export"


class AccountStatus(StrEnum):
    """账号状态（通用，站点细节进 profile）。"""

    NEW = "new"
    REGISTERING = "registering"
    ACTIVE = "active"
    NEED_RELOGIN = "need_relogin"
    FAILED = "failed"
    DEAD = "dead"


@dataclass
class JobSpec:
    """创建任务时的输入规格。"""

    provider: str
    type: JobType
    input: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None
    priority: int = 100


@dataclass
class Job:
    """持久化任务实体。"""

    id: str
    provider_id: str
    type: JobType
    status: JobStatus
    stage: str = ""
    message: str = ""
    priority: int = 100
    attempt: int = 0
    max_attempts: int = 1
    input: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    idempotency_key: str | None = None
    worker_id: str | None = None
    cancel_requested: bool = False
    created_at: datetime = field(default_factory=utc_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @staticmethod
    def new_id() -> str:
        """生成新任务 ID。"""
        return str(uuid4())


@dataclass
class JobEvent:
    """任务进度/日志事件。"""

    id: str
    job_id: str
    ts: datetime
    stage: str
    level: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def new_id() -> str:
        """生成新事件 ID。"""
        return str(uuid4())


@dataclass
class RegisterResult:
    """注册或重登的标准结果。"""

    ok: bool
    email: str | None = None
    account_profile: dict[str, Any] = field(default_factory=dict)
    secrets: dict[str, Any] = field(default_factory=dict)
    message: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
