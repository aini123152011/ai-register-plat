"""远程 YesCaptcha 厂商适配。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from rmf_captcha.config import BackendConfig
from rmf_captcha.errors import CaptchaError
from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaToken


class YesCaptchaVendorBackend:
    """调用官方 YesCaptcha createTask / getTaskResult。"""

    def __init__(self, config: BackendConfig, *, client: httpx.AsyncClient | None = None) -> None:
        """初始化。

        参数:
            config: 须包含 api_key 与 base_url。
            client: 可选共享客户端。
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
            self._client = httpx.AsyncClient(timeout=45.0)
        return self._client

    async def aclose(self) -> None:
        """关闭自有客户端。"""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def supports(self, kind: str) -> bool:
        """是否支持挑战类型。"""
        return kind in self.config.kinds

    async def health(self) -> CaptchaHealth:
        """厂商后端：有 key 即视为配置可用（不做真实扣费探测）。"""
        if not self.config.enabled:
            return CaptchaHealth(backend_id=self.id, ok=False, message="已禁用")
        if not (self.config.api_key or "").strip():
            return CaptchaHealth(backend_id=self.id, ok=False, message="缺少 vendor key")
        return CaptchaHealth(
            backend_id=self.id,
            ok=True,
            inflight=self._inflight,
            message="configured",
        )

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """远程求解 Turnstile。"""
        if not self.config.enabled:
            raise CaptchaError("后端已禁用", backend_id=self.id)
        key = (self.config.api_key or "").strip()
        if not key:
            raise CaptchaError("缺少厂商 API Key", backend_id=self.id, retryable=False)
        if not self.supports(challenge.kind):
            raise CaptchaError(f"不支持 {challenge.kind}", backend_id=self.id)

        async with self._sem:
            self._inflight += 1
            started = time.perf_counter()
            try:
                return await self._solve_locked(challenge, key, started)
            finally:
                self._inflight -= 1

    async def _solve_locked(
        self,
        challenge: CaptchaChallenge,
        api_key: str,
        started: float,
    ) -> CaptchaToken:
        """持锁求解。"""
        client = await self._get_client()
        base = self.config.base_url.rstrip("/")
        task_types: list[str] = []
        if self.config.premium:
            task_types.extend(["TurnstileTaskProxylessM1", "TurnstileTaskProxyless"])
        else:
            task_types.append("TurnstileTaskProxyless")

        last_err = "unknown"
        for task_type in task_types:
            task: dict[str, Any] = {
                "type": task_type,
                "websiteURL": challenge.website_url,
                "websiteKey": challenge.website_key,
            }
            # vendor proxy_mode 默认 ignore
            create_body = {"clientKey": api_key, "task": task}
            try:
                resp = await client.post(f"{base}/createTask", json=create_body, timeout=45.0)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPError as e:
                last_err = f"{task_type}: 网络错误 {e}"
                continue

            if int(data.get("errorId") or 0) != 0:
                last_err = f"{task_type}: {data.get('errorCode')}: {data.get('errorDescription')}"
                continue
            task_id = data.get("taskId")
            if not task_id:
                last_err = f"{task_type}: 无 taskId"
                continue

            try:
                token = await self._poll(client, base, api_key, str(task_id), started)
                return token
            except CaptchaError as e:
                last_err = str(e)
                continue

        raise CaptchaError(
            f"厂商求解失败: {last_err}",
            backend_id=self.id,
            retryable=True,
        )

    async def _poll(
        self,
        client: httpx.AsyncClient,
        base: str,
        api_key: str,
        task_id: str,
        started: float,
    ) -> CaptchaToken:
        """轮询结果。"""
        deadline = time.monotonic() + float(self.config.timeout_sec)
        body = {"clientKey": api_key, "taskId": task_id}
        while time.monotonic() < deadline:
            resp = await client.post(f"{base}/getTaskResult", json=body, timeout=45.0)
            resp.raise_for_status()
            result = resp.json()
            if int(result.get("errorId") or 0) != 0:
                raise CaptchaError(
                    f"{result.get('errorCode')}: {result.get('errorDescription')}",
                    backend_id=self.id,
                )
            if str(result.get("status") or "") == "ready":
                solution = result.get("solution") or {}
                token = solution.get("token") or solution.get("gRecaptchaResponse")
                if not token:
                    raise CaptchaError(f"无 token: {result}", backend_id=self.id)
                elapsed = int((time.perf_counter() - started) * 1000)
                return CaptchaToken(
                    token=str(token),
                    backend_id=self.id,
                    elapsed_ms=elapsed,
                    raw={"taskId": task_id},
                )
            await asyncio.sleep(float(self.config.poll_interval_sec))
        raise CaptchaError(f"厂商轮询超时 taskId={task_id}", backend_id=self.id)
