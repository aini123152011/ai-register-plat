"""把 RMF CaptchaSolver 接到 xconsole 的同步 solve_turnstile 接口。"""

from __future__ import annotations

import asyncio
from typing import Any

from rmf_core.ports.captcha import CaptchaChallenge, CaptchaSolver


class RmfCaptchaBridge:
    """供 xconsole / 同步代码调用的 Turnstile 桥。

    在已有事件循环线程内用 ``asyncio.run_coroutine_threadsafe``，
    在纯同步线程内用 ``asyncio.run``。
    """

    def __init__(self, solver: CaptchaSolver) -> None:
        """初始化。

        参数:
            solver: RMF CaptchaSolver（通常为 Router）。
        """
        self._solver = solver

    def solve_turnstile(
        self,
        website_url: str,
        website_key: str,
        *,
        premium: bool = False,
        fallback_non_premium: bool = True,
        proxy: str | None = None,
    ) -> str:
        """同步求解 Turnstile，返回 token 字符串。

        参数:
            website_url: 页面 URL。
            website_key: sitekey。
            premium/fallback_non_premium: 保留签名兼容，本地 Router 忽略。
            proxy: 可选代理（passthrough 时由后端使用）。
        """
        _ = (premium, fallback_non_premium)
        challenge = CaptchaChallenge(
            kind="turnstile",
            website_url=website_url,
            website_key=website_key,
            proxy=proxy,
        )
        token = _run_async(self._solver.solve(challenge))
        return token.token


def _run_async(coro: Any) -> Any:
    """在同步上下文中运行协程。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # 已在事件循环中：不能 asyncio.run，用新线程跑
    import concurrent.futures

    def _target() -> Any:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_target).result()
