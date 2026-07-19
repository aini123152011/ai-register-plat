"""YesCaptcha 兼容 HTTP 客户端（inline / fleet 自建服务）。"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from rmf_captcha.config import BackendConfig, ProxyMode
from rmf_captcha.errors import CaptchaError
from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaToken


def _apply_proxy(challenge: CaptchaChallenge, mode: ProxyMode) -> str | None:
    """按 proxy_mode 决定是否把代理写入任务。"""
    if mode == "ignore" or mode == "off":
        return None
    # passthrough
    return (challenge.proxy or "").strip() or None


class YesCaptchaHttpBackend:
    """对接自建 rmf-captcha / turnstile-solver 的兼容协议。"""

    def __init__(self, config: BackendConfig, *, client: httpx.AsyncClient | None = None) -> None:
        """初始化。

        参数:
            config: 后端配置。
            client: 可选共享 httpx 客户端。
        """
        self.id = config.id
        self.config = config
        self._client = client
        self._owns_client = client is None
        self._sem = asyncio.Semaphore(config.max_inflight)
        self._inflight = 0

    async def _get_client(self) -> httpx.AsyncClient:
        """懒创建客户端。"""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def aclose(self) -> None:
        """关闭自有客户端。"""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def supports(self, kind: str) -> bool:
        """是否支持该挑战类型。"""
        return kind in self.config.kinds

    async def health(self) -> CaptchaHealth:
        """探测 /health 或根路径。"""
        if not self.config.enabled:
            return CaptchaHealth(backend_id=self.id, ok=False, message="已禁用")
        base = self.config.base_url.rstrip("/")
        if not base:
            return CaptchaHealth(backend_id=self.id, ok=False, message="缺少 base_url")
        client = await self._get_client()
        started = time.perf_counter()
        try:
            for path in ("/health", "/"):
                try:
                    resp = await client.get(f"{base}{path}", timeout=3.0)
                    if resp.status_code < 500:
                        latency = (time.perf_counter() - started) * 1000
                        return CaptchaHealth(
                            backend_id=self.id,
                            ok=True,
                            inflight=self._inflight,
                            message="ok",
                            latency_ms=latency,
                        )
                except httpx.HTTPError:
                    continue
            return CaptchaHealth(
                backend_id=self.id,
                ok=False,
                inflight=self._inflight,
                message="健康检查失败",
            )
        except Exception as e:  # noqa: BLE001
            return CaptchaHealth(
                backend_id=self.id,
                ok=False,
                inflight=self._inflight,
                message=str(e),
            )

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """createTask + 轮询 getTaskResult。"""
        if not self.config.enabled:
            raise CaptchaError("后端已禁用", backend_id=self.id, retryable=True)
        if not self.supports(challenge.kind):
            raise CaptchaError(
                f"不支持挑战类型 {challenge.kind}",
                backend_id=self.id,
                retryable=True,
            )
        base = self.config.base_url.rstrip("/")
        if not base:
            raise CaptchaError("缺少 base_url", backend_id=self.id, retryable=False)

        async with self._sem:
            self._inflight += 1
            started = time.perf_counter()
            try:
                return await self._solve_locked(base, challenge, started)
            finally:
                self._inflight -= 1

    async def _solve_locked(
        self,
        base: str,
        challenge: CaptchaChallenge,
        started: float,
    ) -> CaptchaToken:
        """在持有并发闸门时执行求解。"""
        client = await self._get_client()
        proxy = _apply_proxy(challenge, self.config.proxy_mode)
        task: dict[str, Any] = {
            "type": "TurnstileTaskProxyless",
            "websiteURL": challenge.website_url,
            "websiteKey": challenge.website_key,
        }
        if challenge.action:
            task["action"] = challenge.action
        if challenge.cdata:
            task["cdata"] = challenge.cdata
        if proxy:
            task["proxy"] = proxy

        create_body = {
            "clientKey": self.config.api_key or "local",
            "task": task,
        }
        try:
            resp = await client.post(f"{base}/createTask", json=create_body, timeout=45.0)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            raise CaptchaError(f"createTask 网络错误: {e}", backend_id=self.id) from e
        except ValueError as e:
            raise CaptchaError(f"createTask 响应非 JSON: {e}", backend_id=self.id) from e

        if int(data.get("errorId") or 0) != 0:
            raise CaptchaError(
                f"createTask 失败: {data.get('errorCode')}: {data.get('errorDescription')}",
                backend_id=self.id,
            )
        task_id = data.get("taskId")
        if not task_id:
            raise CaptchaError(f"createTask 无 taskId: {data}", backend_id=self.id)

        deadline = time.monotonic() + float(self.config.timeout_sec)
        poll_body = {
            "clientKey": self.config.api_key or "local",
            "taskId": task_id,
        }
        while time.monotonic() < deadline:
            try:
                resp = await client.post(
                    f"{base}/getTaskResult",
                    json=poll_body,
                    timeout=45.0,
                )
                resp.raise_for_status()
                result = resp.json()
            except httpx.HTTPError as e:
                raise CaptchaError(f"getTaskResult 网络错误: {e}", backend_id=self.id) from e

            if int(result.get("errorId") or 0) != 0:
                raise CaptchaError(
                    f"getTaskResult 错误: {result.get('errorCode')}: {result.get('errorDescription')}",
                    backend_id=self.id,
                )

            status = str(result.get("status") or "")
            if status == "ready":
                solution = result.get("solution") or {}
                token = (
                    solution.get("token")
                    or solution.get("gRecaptchaResponse")
                    or solution.get("value")
                )
                if not token or str(token) == "CAPTCHA_FAIL":
                    raise CaptchaError(
                        f"求解失败: {result}",
                        backend_id=self.id,
                        retryable=True,
                    )
                elapsed = int((time.perf_counter() - started) * 1000)
                return CaptchaToken(
                    token=str(token),
                    backend_id=self.id,
                    elapsed_ms=elapsed,
                    raw={"taskId": task_id, "status": status},
                )

            # 兼容部分实现把 value 直接放顶层
            value = result.get("value")
            if value and value != "CAPTCHA_FAIL" and status in {"", "ready"}:
                elapsed = int((time.perf_counter() - started) * 1000)
                return CaptchaToken(
                    token=str(value),
                    backend_id=self.id,
                    elapsed_ms=elapsed,
                    raw={"taskId": task_id},
                )
            if value == "CAPTCHA_FAIL":
                raise CaptchaError("CAPTCHA_FAIL", backend_id=self.id, retryable=True)

            await asyncio.sleep(float(self.config.poll_interval_sec))

        raise CaptchaError(
            f"轮询超时（{self.config.timeout_sec}s）taskId={task_id}",
            backend_id=self.id,
            retryable=True,
        )


def is_private_or_loopback(url: str) -> bool:
    """粗判 URL 主机是否为 loopback/私网（用于允许列表提示，非完整 SSRF 防护）。"""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    if host.startswith("10.") or host.startswith("192.168."):
        return True
    if host.startswith("172."):
        parts = host.split(".")
        if len(parts) >= 2 and parts[1].isdigit():
            n = int(parts[1])
            if 16 <= n <= 31:
                return True
    return False
