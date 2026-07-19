"""RMF 统一异常层级。

业务可预期失败应转换为带稳定 error_code 的异常，避免一律变成 500。
"""

from __future__ import annotations


class RmfError(Exception):
    """框架根异常。"""

    def __init__(self, message: str = "") -> None:
        """初始化。

        参数:
            message: 人类可读说明（中文优先）。
        """
        super().__init__(message)
        self.message = message


class ValidationAppError(RmfError):
    """请求或输入校验失败（对应 HTTP 400 类）。"""


class NotFoundError(RmfError):
    """资源不存在（对应 HTTP 404）。"""


class ConflictError(RmfError):
    """资源冲突或幂等键冲突（对应 HTTP 409）。"""


class CancellationError(RmfError):
    """协作式取消：任务被用户或系统请求停止。"""


class StoreError(RmfError):
    """持久化层失败。"""


class ProviderError(RmfError):
    """Provider 业务失败，必须携带稳定 error_code。"""

    def __init__(
        self,
        error_code: str,
        *,
        message: str = "",
        stage: str | None = None,
        retryable: bool = False,
        detail: str = "",
    ) -> None:
        """初始化业务失败。

        参数:
            error_code: 稳定英文错误码（如 captcha_fail）。
            message: 面向用户的中文说明。
            stage: 失败阶段（probe/captcha/mail/protocol/export 等）。
            retryable: 是否值得自动重试。
            detail: 额外细节（勿含密钥）。
        """
        text = message or detail or error_code
        super().__init__(text)
        self.error_code = error_code
        self.stage = stage
        self.retryable = retryable
        self.detail = detail
