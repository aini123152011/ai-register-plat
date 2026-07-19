"""Captcha 客户端错误。"""

from __future__ import annotations

from rmf_core.errors import RmfError


class CaptchaError(RmfError):
    """验证码求解失败（网络、协议或 CAPTCHA_FAIL）。"""

    def __init__(
        self,
        message: str,
        *,
        backend_id: str | None = None,
        retryable: bool = True,
    ) -> None:
        """初始化。

        参数:
            message: 中文说明。
            backend_id: 失败后端标识。
            retryable: 是否值得换后端或重试。
        """
        super().__init__(message)
        self.backend_id = backend_id
        self.retryable = retryable
