"""Provider 注册表。

进程内维护已加载插件；测试可替换默认实例。
"""

from __future__ import annotations

from typing import Iterable

from rmf_core.errors import ValidationAppError
from rmf_core.provider import RegisterProvider


class ProviderRegistry:
    """线程内简单注册表（asyncio 单进程足够）。"""

    def __init__(self) -> None:
        """初始化空注册表。"""
        self._providers: dict[str, RegisterProvider] = {}

    def register(self, provider: RegisterProvider) -> None:
        """注册或覆盖一个 Provider。

        参数:
            provider: 实现 SPI 的插件实例。
        """
        pid = (provider.id or "").strip()
        if not pid:
            raise ValidationAppError("Provider.id 不能为空")
        self._providers[pid] = provider

    def get(self, provider_id: str) -> RegisterProvider:
        """按 id 获取 Provider，不存在则抛 ValidationAppError。"""
        key = (provider_id or "").strip()
        if key not in self._providers:
            raise ValidationAppError(f"未知 Provider: {provider_id}")
        return self._providers[key]

    def list(self) -> list[RegisterProvider]:
        """返回全部已注册 Provider（按 id 排序）。"""
        return [self._providers[k] for k in sorted(self._providers)]

    def ids(self) -> list[str]:
        """返回全部 Provider id。"""
        return sorted(self._providers.keys())


_default_registry = ProviderRegistry()


def get_default_registry() -> ProviderRegistry:
    """返回进程默认注册表。"""
    return _default_registry


def reset_default_registry(providers: Iterable[RegisterProvider] | None = None) -> ProviderRegistry:
    """重置默认注册表（主要用于测试）。

    参数:
        providers: 可选的初始插件列表。
    """
    global _default_registry
    _default_registry = ProviderRegistry()
    if providers:
        for p in providers:
            _default_registry.register(p)
    return _default_registry
