"""代理配置。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ProxyMode = Literal["fake", "static"]


class ProxySettings(BaseSettings):
    """``RMF_PROXY_*`` 配置。"""

    model_config = SettingsConfigDict(env_prefix="RMF_PROXY_", env_file=".env", extra="ignore")

    mode: ProxyMode = Field(default="fake", description="fake 或 static 列表")
    # 逗号或换行分隔的代理 URL
    urls: str = Field(default="", description="代理列表")
    strategy: Literal["round_robin", "random"] = Field(default="round_robin")
