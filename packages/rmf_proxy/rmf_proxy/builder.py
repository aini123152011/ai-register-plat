"""装配 ProxyPool。"""

from __future__ import annotations

from rmf_core.fakes import FakeProxy
from rmf_core.ports.proxy import ProxyPool
from rmf_proxy.config import ProxySettings
from rmf_proxy.static_pool import StaticProxyPool


def build_proxy_pool(settings: ProxySettings | None = None) -> ProxyPool:
    """构建代理池。"""
    settings = settings or ProxySettings()
    if settings.mode == "static" and settings.urls.strip():
        raw = settings.urls.replace("\n", ",").replace(";", ",")
        urls = [u.strip() for u in raw.split(",") if u.strip()]
        return StaticProxyPool(urls, strategy=settings.strategy)
    return FakeProxy()
