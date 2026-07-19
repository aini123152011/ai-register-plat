"""邮箱适配配置。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MailMode = Literal["fake", "legacy"]


class MailSettings(BaseSettings):
    """``RMF_MAIL_*`` 环境变量。"""

    model_config = SettingsConfigDict(env_prefix="RMF_MAIL_", env_file=".env", extra="ignore")

    mode: MailMode = Field(
        default="fake",
        description="fake=演示；legacy=调用上级 moemail 多厂商",
    )
    provider: str = Field(
        default="moemail",
        description="moemail|yyds|gptmail|cfmail|duckmail",
    )
    api_key: str = Field(default="", description="邮箱服务 API Key")
    base_url: str = Field(default="", description="邮箱服务 Base URL")
    domain: str = Field(default="", description="邮箱域名（可选）")
    poll_interval_sec: float = Field(default=2.0, gt=0, description="收信轮询间隔")
