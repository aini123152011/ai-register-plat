"""Register Machine Framework 核心包。

提供领域模型、错误类型、端口协议、Provider SPI 与任务运行时。
本包不得包含任何具体站点 URL 或业务协议细节。
"""

from rmf_core.errors import (
    CancellationError,
    ProviderError,
    RmfError,
    StoreError,
    ValidationAppError,
)
from rmf_core.models import (
    AccountStatus,
    Job,
    JobEvent,
    JobSpec,
    JobStatus,
    JobType,
    RegisterResult,
)
from rmf_core.provider import JobContext, RegisterProvider
from rmf_core.registry import ProviderRegistry, get_default_registry

__all__ = [
    "AccountStatus",
    "CancellationError",
    "Job",
    "JobContext",
    "JobEvent",
    "JobSpec",
    "JobStatus",
    "JobType",
    "ProviderError",
    "ProviderRegistry",
    "RegisterProvider",
    "RegisterResult",
    "RmfError",
    "StoreError",
    "ValidationAppError",
    "get_default_registry",
]

__version__ = "0.1.0"
