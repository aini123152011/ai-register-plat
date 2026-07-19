"""任务运行时：抢占队列并调用 Provider。"""

from __future__ import annotations

import asyncio
import logging
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from rmf_core.errors import CancellationError, ProviderError, RmfError
from rmf_core.fakes import FakeCaptcha, FakeMail, FakeProxy
from rmf_core.models import Job, JobType, RegisterResult
from rmf_core.ports.captcha import CaptchaSolver
from rmf_core.ports.mail import MailProvider
from rmf_core.ports.proxy import ProxyPool
from rmf_core.ports.store import AccountStore, JobStore
from rmf_core.provider import JobContext
from rmf_core.registry import ProviderRegistry, get_default_registry

logger = logging.getLogger("rmf.runtime")

# (job, result, account_id) -> optional dict 写入 job result
PostSuccessHook = Callable[
    [Job, RegisterResult, str | None],
    Awaitable[dict[str, Any] | None],
]


class JobRunner:
    """单 worker 任务执行器。"""

    def __init__(
        self,
        *,
        jobs: JobStore,
        accounts: AccountStore,
        registry: ProviderRegistry | None = None,
        captcha: CaptchaSolver | None = None,
        mail: MailProvider | None = None,
        proxy: ProxyPool | None = None,
        worker_id: str = "worker-1",
        poll_interval: float = 0.2,
        post_success_hooks: list[PostSuccessHook] | None = None,
    ) -> None:
        """初始化运行时。

        参数:
            jobs: 任务存储。
            accounts: 账号存储。
            registry: Provider 注册表，默认全局表。
            captcha/mail/proxy: 端口实现，默认 Fake。
            worker_id: 本 worker 标识。
            poll_interval: 空闲轮询间隔（秒）。
            post_success_hooks: 成功落库后的钩子（如自动上传）。
        """
        self.jobs = jobs
        self.accounts = accounts
        self.registry = registry or get_default_registry()
        self.captcha = captcha or FakeCaptcha()
        self.mail = mail or FakeMail()
        self.proxy = proxy or FakeProxy()
        self.worker_id = worker_id
        self.poll_interval = poll_interval
        self.post_success_hooks = list(post_success_hooks or [])
        self._stopped = asyncio.Event()

    def stop(self) -> None:
        """请求停止轮询循环。"""
        self._stopped.set()

    async def run_forever(self) -> None:
        """持续抢占并执行任务，直到 stop。"""
        logger.info("worker 启动 worker_id=%s", self.worker_id)
        while not self._stopped.is_set():
            job = await self.jobs.claim_next_job(self.worker_id)
            if job is None:
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=self.poll_interval)
                except asyncio.TimeoutError:
                    continue
                break
            await self.execute_job(job.id)
        logger.info("worker 已停止 worker_id=%s", self.worker_id)

    async def execute_job(self, job_id: str) -> None:
        """执行指定任务（假定已被 claim 或 status=running）。"""
        job = await self.jobs.get_job(job_id)
        if job is None:
            return

        try:
            provider = self.registry.get(job.provider_id)
        except RmfError as e:
            await self.jobs.fail(
                job_id,
                error_code="provider_unavailable",
                message=str(e),
                stage="probe",
            )
            return

        # dry_run 任务强制使用假邮箱/假代理，避免误打真实服务
        use_dry = bool((job.input or {}).get("dry_run", False))
        if job.provider_id == "demo":
            # demo 永远不依赖真实邮箱/代理
            use_dry = True
        mail_impl = FakeMail() if use_dry else self.mail
        proxy_impl = FakeProxy() if use_dry else self.proxy
        captcha_impl = FakeCaptcha() if use_dry else self.captcha

        ctx = JobContext(
            job_id=job.id,
            provider_id=job.provider_id,
            input=dict(job.input or {}),
            captcha=captcha_impl,
            mail=mail_impl,
            proxy=proxy_impl,
            jobs=self.jobs,
            accounts=self.accounts,
            secrets={},
            logger=logger,
        )

        try:
            await ctx.progress("starting", "开始执行任务")
            await ctx.check_cancel_async()

            if job.type == JobType.REGISTER:
                if "register" not in provider.capabilities:
                    raise ProviderError(
                        "provider_unavailable",
                        message="Provider 不支持 register",
                        stage="probe",
                    )
                result = await provider.register(ctx)
            elif job.type == JobType.RELOGIN:
                account = dict(job.input.get("account") or {})
                result = await provider.relogin(ctx, account)
            elif job.type == JobType.ALIVE:
                account = dict(job.input.get("account") or {})
                summary = await provider.check_alive(ctx, account)
                await self.jobs.complete(job_id, {"alive": summary}, message="测活完成")
                return
            else:
                raise ProviderError(
                    "validation_error",
                    message=f"Phase 0 暂不支持任务类型: {job.type}",
                    stage="probe",
                )

            if not result.ok:
                await self.jobs.fail(
                    job_id,
                    error_code="internal",
                    message=result.message or "Provider 返回失败",
                    stage="protocol",
                )
                return

            account_id = None
            if result.email:
                account_id = await self.accounts.upsert_account(
                    provider_id=job.provider_id,
                    email=result.email,
                    status="active",
                    profile=result.account_profile,
                    secrets=result.secrets or None,
                )

            payload: dict[str, Any] = {
                "email": result.email,
                "account_id": account_id,
                "profile": result.account_profile,
                "message": result.message,
                "raw": result.raw,
            }
            # 不在 job.result 中落明文 secrets
            if result.secrets:
                payload["secrets_present"] = True
                payload["secret_keys"] = sorted(str(k) for k in result.secrets.keys())

            # 成功钩子：自动上传等（失败不推翻任务成功）
            for hook in self.post_success_hooks:
                try:
                    extra = await hook(job, result, account_id)
                    if isinstance(extra, dict) and extra:
                        payload.update(extra)
                except Exception as hook_err:  # noqa: BLE001
                    logger.warning(
                        "post_success_hook 失败 job_id=%s err=%s",
                        job_id,
                        hook_err,
                    )
                    payload["auto_upload_error"] = str(hook_err)[:300]

            await self.jobs.complete(job_id, payload, message=result.message or "成功")
        except CancellationError as e:
            await self.jobs.cancel(job_id, message=str(e) or "已取消")
        except ProviderError as e:
            await self.jobs.fail(
                job_id,
                error_code=e.error_code,
                message=e.message or str(e),
                stage=e.stage,
            )
        except Exception as e:  # noqa: BLE001 — 收口为 internal，并记栈
            # 将 CaptchaError 等映射为业务错误码
            msg = str(e)
            code = "internal"
            stage = "internal"
            low = msg.lower()
            if "captcha" in low or "turnstile" in low or "过盾" in msg:
                code, stage = "captcha_fail", "captcha"
            elif "mail" in low or "邮箱" in msg or "inbox" in low:
                code, stage = "mail_timeout", "mail"
            logger.exception("任务执行未预期异常 job_id=%s", job_id)
            await self.jobs.fail(
                job_id,
                error_code=code,
                message=f"{'过盾失败' if code=='captcha_fail' else '内部错误'}: {e}",
                stage=stage,
            )
            await self.jobs.append_event(
                job_id,
                stage=stage,
                message=traceback.format_exc()[-2000:],
                level="error",
            )
