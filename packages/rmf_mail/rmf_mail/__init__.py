"""RMF 邮箱适配包。

默认实现基于上级 Cracker 的 ``moemail`` 模块（多厂商统一 create/fetch）。
未配置密钥时 build 会回落 FakeMail。
"""

from rmf_mail.builder import build_mail_provider
from rmf_mail.config import MailSettings
from rmf_mail.legacy_mail import LegacyMailProvider

__all__ = [
    "LegacyMailProvider",
    "MailSettings",
    "build_mail_provider",
]

__version__ = "0.1.0"
