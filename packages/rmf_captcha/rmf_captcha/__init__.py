"""RMF Captcha 客户端子系统。

提供多后端路由（inline / fleet / vendor / failover），
Worker 只依赖 CaptchaSolver 端口。
"""

from rmf_captcha.builder import build_captcha_solver
from rmf_captcha.config import BackendConfig, CaptchaSettings
from rmf_captcha.errors import CaptchaError
from rmf_captcha.router import CaptchaRouter

__all__ = [
    "BackendConfig",
    "CaptchaError",
    "CaptchaRouter",
    "CaptchaSettings",
    "build_captcha_solver",
]

__version__ = "0.1.0"
