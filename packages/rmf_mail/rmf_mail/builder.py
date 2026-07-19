"""装配 MailProvider。"""

from __future__ import annotations

from rmf_core.fakes import FakeMail
from rmf_core.ports.mail import MailProvider
from rmf_mail.config import MailSettings
from rmf_mail.legacy_mail import LegacyMailProvider


def build_mail_provider(settings: MailSettings | None = None) -> MailProvider:
    """按配置构建邮箱实现。

    - mode=fake：FakeMail（默认，测试/无密钥）
    - mode=legacy：上级 moemail（需 api_key 等；缺 key 时仍尝试，失败由调用方处理）
    """
    settings = settings or MailSettings()
    if settings.mode == "legacy":
        # 无 key 时对 moemail 会失败；允许运维显式选择 legacy
        return LegacyMailProvider(settings)
    return FakeMail()
