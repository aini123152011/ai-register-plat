"""端口（Ports）协议集合。

Core 只定义接口，实现位于 store / captcha / mail 等适配包。
"""

from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaSolver, CaptchaToken
from rmf_core.ports.mail import Inbox, MailProvider
from rmf_core.ports.proxy import ProxyLease, ProxyPool
from rmf_core.ports.store import AccountStore, JobStore

__all__ = [
    "AccountStore",
    "CaptchaChallenge",
    "CaptchaHealth",
    "CaptchaSolver",
    "CaptchaToken",
    "Inbox",
    "JobStore",
    "MailProvider",
    "ProxyLease",
    "ProxyPool",
]
