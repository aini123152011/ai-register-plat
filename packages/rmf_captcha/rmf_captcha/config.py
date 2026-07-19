"""Captcha 配置模型与环境变量解析。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ProxyMode = Literal["off", "passthrough", "ignore"]
CaptchaMode = Literal["fake", "inline", "fleet", "vendor", "failover"]
Policy = Literal["priority", "weighted", "failover"]
BackendType = Literal["fake", "yescaptcha_http", "yescaptcha_vendor"]


class BackendConfig(BaseModel):
    """单个 Captcha 后端配置。"""

    id: str = Field(description="稳定后端标识")
    type: BackendType = Field(description="后端类型")
    base_url: str = Field(default="", description="HTTP 基址")
    api_key: str = Field(default="local", description="clientKey / 厂商密钥")
    weight: int = Field(default=1, ge=1, description="加权调度权重")
    priority: int = Field(default=100, description="数值越小越优先")
    max_inflight: int = Field(default=4, ge=1, description="客户端并发上限")
    timeout_sec: float = Field(default=120.0, gt=0, description="单次 solve 超时秒")
    poll_interval_sec: float = Field(default=1.0, gt=0, description="轮询间隔秒")
    proxy_mode: ProxyMode = Field(default="off", description="代理传递策略")
    kinds: list[str] = Field(default_factory=lambda: ["turnstile"], description="支持的挑战类型")
    enabled: bool = Field(default=True, description="是否启用")
    premium: bool = Field(default=False, description="厂商是否优先 premium 任务类型")


class CaptchaSettings(BaseSettings):
    """从 RMF_CAPTCHA_* 环境变量加载的快捷配置。"""

    model_config = SettingsConfigDict(env_prefix="RMF_CAPTCHA_", env_file=".env", extra="ignore")

    mode: CaptchaMode = Field(default="fake", description="快捷模式")
    url: str = Field(default="http://127.0.0.1:5072", description="inline 单节点 URL")
    fleet_urls: str = Field(default="", description="逗号分隔的 fleet URL 列表")
    fleet_max_inflight: int = Field(default=4, ge=1)
    vendor: str = Field(default="yescaptcha", description="厂商名")
    vendor_key: str = Field(default="", description="厂商 API Key")
    vendor_endpoint: str = Field(
        default="https://api.yescaptcha.com",
        description="厂商 API 根地址",
    )
    vendor_max_inflight: int = Field(default=50, ge=1)
    vendor_premium: bool = Field(default=True)
    global_max_inflight: int = Field(default=32, ge=1)
    policy: Policy = Field(default="failover")
    circuit_fail_threshold: int = Field(default=3, ge=1, description="连续失败熔断阈值")
    circuit_open_sec: float = Field(default=30.0, gt=0, description="熔断打开秒数")

    def build_backends(self) -> list[BackendConfig]:
        """按 mode 展开为后端列表。"""
        mode = self.mode
        if mode == "fake":
            return [
                BackendConfig(
                    id="fake",
                    type="fake",
                    priority=1,
                    max_inflight=self.global_max_inflight,
                )
            ]

        backends: list[BackendConfig] = []

        if mode in {"inline", "failover"}:
            backends.append(
                BackendConfig(
                    id="inline",
                    type="yescaptcha_http",
                    base_url=self.url.rstrip("/"),
                    api_key="local",
                    priority=10,
                    max_inflight=self.fleet_max_inflight,
                    proxy_mode="off",
                )
            )

        if mode in {"fleet", "failover"} and self.fleet_urls.strip():
            urls = [u.strip().rstrip("/") for u in self.fleet_urls.split(",") if u.strip()]
            for i, url in enumerate(urls):
                backends.append(
                    BackendConfig(
                        id=f"fleet-{i + 1}",
                        type="yescaptcha_http",
                        base_url=url,
                        api_key="local",
                        weight=1,
                        priority=10,
                        max_inflight=self.fleet_max_inflight,
                        proxy_mode="passthrough",
                    )
                )

        if mode in {"vendor", "failover"}:
            if self.vendor_key.strip() or mode == "vendor":
                backends.append(
                    BackendConfig(
                        id=f"{self.vendor}-cloud",
                        type="yescaptcha_vendor",
                        base_url=self.vendor_endpoint.rstrip("/"),
                        api_key=self.vendor_key,
                        priority=100,
                        max_inflight=self.vendor_max_inflight,
                        proxy_mode="ignore",
                        premium=self.vendor_premium,
                    )
                )

        # failover 但未配 fleet_urls 时保留 inline；若只有 vendor 也 ok
        if mode == "failover" and not backends:
            backends.append(
                BackendConfig(id="fake", type="fake", priority=1, max_inflight=8)
            )

        # pure fleet 无 URL 时回退 fake 避免空路由
        if mode == "fleet" and not any(b.type == "yescaptcha_http" for b in backends):
            backends.append(
                BackendConfig(id="fake", type="fake", priority=1, max_inflight=8)
            )

        return backends

    def resolved_policy(self) -> Policy:
        """返回调度策略。"""
        if self.mode == "failover":
            return "failover"
        if self.mode == "fleet":
            return "weighted"
        return self.policy
