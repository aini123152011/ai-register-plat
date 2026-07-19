"""API 进程配置。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """从环境变量加载的运行配置。"""

    model_config = SettingsConfigDict(env_prefix="RMF_", env_file=".env", extra="ignore")

    host: str = Field(default="127.0.0.1", description="监听地址")
    port: int = Field(default=8788, description="监听端口")
    data_dir: Path = Field(default=Path("./data"), description="数据目录")
    worker_embedded: bool = Field(default=True, description="是否在 API 进程内嵌 worker")
    worker_id: str = Field(default="api-worker", description="内嵌 worker 标识")
    poll_interval: float = Field(default=0.15, description="抢任务轮询间隔秒")

    captcha_mode: Literal["fake", "inline", "fleet", "vendor", "failover"] = Field(
        default="fake",
        description="Captcha 模式",
    )
    captcha_url: str = Field(default="http://127.0.0.1:5072")
    captcha_fleet_urls: str = Field(default="")
    captcha_vendor_key: str = Field(default="")
    captcha_vendor_endpoint: str = Field(default="https://api.yescaptcha.com")

    mail_mode: Literal["fake", "legacy"] = Field(default="fake", description="邮箱模式")
    mail_provider: str = Field(default="moemail", description="moemail/yyds/...")
    mail_api_key: str = Field(default="")
    mail_base_url: str = Field(default="")
    mail_domain: str = Field(default="")

    proxy_mode: Literal["fake", "static"] = Field(default="fake")
    proxy_urls: str = Field(default="", description="逗号分隔代理列表")
    proxy_strategy: Literal["round_robin", "random"] = Field(default="round_robin")

    # 鉴权
    auth_disabled: bool = Field(
        default=False,
        description="True 时关闭鉴权（仅本地测试）",
    )
    admin_bootstrap_password: str = Field(
        default="",
        description="首次启动写入管理员密码；已存在则忽略除非 force_reset",
    )
    admin_force_reset: bool = Field(default=False, description="强制重置管理员密码")
    session_secret: str = Field(
        default="",
        description="Session HMAC 密钥；空则派生自 secrets_key",
    )
    secrets_key: str = Field(
        default="",
        description="账号 secrets 加密密钥（Fernet 或口令）",
    )

    @property
    def database_path(self) -> Path:
        """SQLite 文件完整路径。"""
        return self.data_dir / "rmf.db"