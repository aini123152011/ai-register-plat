"""HTTP 请求/响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class CreateJobRequest(BaseModel):
    """创建任务请求体。"""

    provider: str = Field(description="Provider 标识，如 demo")
    type: str = Field(default="register", description="任务类型：register/relogin/alive/export")
    input: dict[str, Any] = Field(default_factory=dict, description="Provider 输入")
    idempotency_key: str | None = Field(default=None, description="幂等键")
    priority: int = Field(default=100, description="优先级，数值越小越优先")


class JobResponse(BaseModel):
    """任务详情响应。"""

    id: str
    provider_id: str
    type: str
    status: str
    stage: str
    message: str
    priority: int
    attempt: int
    input: dict[str, Any]
    result: dict[str, Any]
    error_code: str | None = None
    idempotency_key: str | None = None
    worker_id: str | None = None
    cancel_requested: bool = False
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobEventResponse(BaseModel):
    """任务事件响应。"""

    id: str
    job_id: str
    ts: datetime | None = None
    stage: str
    level: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class ProviderInfo(BaseModel):
    """Provider 摘要。"""

    id: str
    display_name: str
    capabilities: list[str]
    input_schema: dict[str, Any]
    export_profiles: list[str]


class HealthResponse(BaseModel):
    """健康检查响应。"""

    ok: bool
    service: str
    providers: list[str]
    database: str
    worker_embedded: bool


class ErrorBody(BaseModel):
    """统一错误体。"""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """错误响应包装。"""

    error: ErrorBody
