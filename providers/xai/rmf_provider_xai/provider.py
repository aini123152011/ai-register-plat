"""xAI Provider：SPI 实现。

- dry_run=True（默认）：不访问外网
- dry_run=False：完整协议（过盾→邮箱码→create_account→SSO→OAuth）
"""

from __future__ import annotations

import asyncio
import secrets
import string
import uuid
from typing import Any

from rmf_core.errors import CancellationError, ProviderError
from rmf_core.models import RegisterResult
from rmf_core.ports.captcha import CaptchaChallenge
from rmf_core.provider import JobContext
from rmf_provider_xai.flow import live_register, live_relogin
from rmf_provider_xai.paths import ensure_legacy_imports


def _random_password(length: int = 16) -> str:
    """生成符合基本复杂度的随机密码。"""
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _bridge_callbacks(ctx: JobContext, loop: asyncio.AbstractEventLoop):
    """构造可在工作线程调用的 progress / cancel 回调。"""

    def progress(stage: str, message: str) -> None:
        fut = asyncio.run_coroutine_threadsafe(ctx.progress(stage, message), loop)
        fut.result(timeout=60)

    def check_cancel() -> None:
        fut = asyncio.run_coroutine_threadsafe(ctx.check_cancel_async(), loop)
        try:
            fut.result(timeout=10)
        except CancellationError:
            raise
        except Exception as e:
            # 包装其它异常
            if "取消" in str(e) or "cancel" in str(e).lower():
                raise CancellationError(str(e)) from e
            raise

    return progress, check_cancel


class XaiProvider:
    """xAI / Grok 账号注册与重登插件。"""

    id = "xai"
    display_name = "xAI / Grok"
    capabilities = {"register", "relogin", "alive_check", "oauth_export"}

    def input_schema(self) -> dict[str, Any]:
        """注册/重登输入 JSON Schema。"""
        return {
            "type": "object",
            "properties": {
                "dry_run": {
                    "type": "boolean",
                    "title": "演练模式（不访问 xAI）",
                    "default": True,
                },
                "email": {
                    "type": "string",
                    "title": "邮箱（重登必填；注册可自动创建临时邮箱）",
                },
                "password": {
                    "type": "string",
                    "title": "密码（可自动生成）",
                },
                "proxy": {
                    "type": "string",
                    "title": "代理 URL（可选）",
                    "default": "",
                },
                "signup_redirect": {
                    "type": "string",
                    "title": "注册 redirect",
                    "default": "grok-com",
                },
                "mail_timeout": {
                    "type": "number",
                    "title": "收信超时秒",
                    "default": 120,
                },
                "given_name": {"type": "string", "default": "User"},
                "family_name": {"type": "string", "default": "Grok"},
            },
            "additionalProperties": True,
        }

    def export_profiles(self) -> list[str]:
        """导出配置名。"""
        return ["grok2api_auth", "sso_raw"]

    async def probe(self, ctx: JobContext) -> dict[str, Any]:
        """探测 captcha 与（非 dry_run 时）注册页 sitekey。"""
        dry = bool(ctx.input.get("dry_run", True))
        health = await ctx.captcha.health()
        out: dict[str, Any] = {
            "dry_run": dry,
            "captcha_ok": health.ok,
            "captcha_backend": health.backend_id,
            "captcha_message": health.message,
        }
        if dry:
            out["sitekey"] = "dry-run"
            return out

        def _scrape() -> dict[str, Any]:
            ensure_legacy_imports()
            from xconsole_client import XConsoleAuthClient
            from xconsole_client import config as C

            proxy = str(ctx.input.get("proxy") or "")
            redirect = str(ctx.input.get("signup_redirect") or "grok-com")
            client = XConsoleAuthClient(
                debug=False,
                proxy=proxy,
                signup_url=f"https://accounts.x.ai/sign-up?redirect={redirect}",
            )
            client.visit_home()
            client.load_signup_page()
            sitekey = str(
                getattr(client, "turnstile_sitekey", None) or C.TURNSTILE_SITEKEY or ""
            ).strip()
            return {"sitekey": sitekey, "signup_url": client.signup_url}

        try:
            scraped = await asyncio.to_thread(_scrape)
            out.update(scraped)
            if not scraped.get("sitekey"):
                raise ProviderError(
                    "protocol_blocked",
                    message="无法获取 Turnstile sitekey",
                    stage="probe",
                )
        except ProviderError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ProviderError(
                "protocol_blocked",
                message=f"探测注册页失败: {e}",
                stage="probe",
                detail=str(e),
            ) from e
        return out

    async def register(self, ctx: JobContext) -> RegisterResult:
        """注册账号（dry_run 或完整 live）。"""
        dry = bool(ctx.input.get("dry_run", True))
        await ctx.check_cancel_async()
        await ctx.progress("probe", "探测依赖")
        probe = await self.probe(ctx)
        if not probe.get("captcha_ok"):
            raise ProviderError(
                "captcha_fail",
                message="验证码后端不可用",
                stage="probe",
                detail=str(probe.get("captcha_message") or ""),
            )

        if dry:
            return await self._register_dry_run(ctx, probe)
        return await self._register_live(ctx, probe)

    async def _register_dry_run(self, ctx: JobContext, probe: dict[str, Any]) -> RegisterResult:
        """无外网演练：含伪 OAuth 导出字段。"""
        await ctx.check_cancel_async()
        await ctx.progress("captcha", "演练过盾")
        token = await ctx.captcha.solve(
            CaptchaChallenge(
                kind="turnstile",
                website_url="https://accounts.x.ai/sign-up?redirect=grok-com",
                website_key=str(probe.get("sitekey") or "0xDRY"),
            )
        )
        await ctx.jobs.append_event(
            ctx.job_id,
            stage="captcha",
            message="演练过盾完成",
            data={"backend_id": token.backend_id, "elapsed_ms": token.elapsed_ms},
        )

        await ctx.progress("mail", "演练邮箱")
        inbox = await ctx.mail.create_inbox()
        code = await ctx.mail.wait_code(inbox)
        await ctx.mail.close(inbox)

        await ctx.progress("protocol", "演练 create_account")
        await ctx.progress("export", "演练 SSO→OAuth 导出")
        email = f"xai-dry-{uuid.uuid4().hex[:8]}@example.test"
        password = _random_password()
        return RegisterResult(
            ok=True,
            email=email,
            account_profile={
                "source": "xai-dry-run",
                "export_profiles": self.export_profiles(),
                "mail_code_len": len(code),
                "auth_key": "dry-run::auth",
            },
            secrets={
                "password": password,
                "sso": "dry-run-sso",
                "access_token": "dry-run-access",
                "refresh_token": "dry-run-refresh",
            },
            message="xAI 演练注册成功（含伪 OAuth 字段，未访问外网）",
            raw={
                "dry_run": True,
                "captcha_backend": token.backend_id,
                "access_token_present": True,
                "refresh_token_present": True,
            },
        )

    async def _register_live(self, ctx: JobContext, probe: dict[str, Any]) -> RegisterResult:
        """完整 live 注册。"""
        loop = asyncio.get_running_loop()
        progress, check_cancel = _bridge_callbacks(ctx, loop)

        proxy = str(ctx.input.get("proxy") or "")
        if not proxy:
            lease = await ctx.proxy.acquire(sticky_key=ctx.job_id)
            proxy = str(lease.proxy_url or "")
        password = str(ctx.input.get("password") or _random_password())
        email = str(ctx.input.get("email") or "").strip().lower()
        mail_timeout = float(ctx.input.get("mail_timeout") or 120)
        redirect = str(ctx.input.get("signup_redirect") or "grok-com")
        signup_url = str(
            probe.get("signup_url")
            or f"https://accounts.x.ai/sign-up?redirect={redirect}"
        )

        inbox = None
        if not email:
            await ctx.progress("mail", "创建临时邮箱")
            inbox = await ctx.mail.create_inbox()
            email = inbox.address

        def wait_mail_code() -> str:
            if inbox is None:
                raise RuntimeError("无收件箱且未提供 email 验证码")

            async def _wait() -> str:
                return await ctx.mail.wait_code(inbox, timeout=mail_timeout)

            fut = asyncio.run_coroutine_threadsafe(_wait(), loop)
            return str(fut.result(timeout=mail_timeout + 30))

        def _run() -> dict[str, Any]:
            return live_register(
                email=email,
                password=password,
                captcha_solver=ctx.captcha,
                proxy=proxy,
                signup_url=signup_url,
                wait_mail_code=wait_mail_code if inbox is not None else None,
                mail_code=str(ctx.input.get("mail_code") or "") or None,
                progress=progress,
                check_cancel=check_cancel,
            )

        try:
            info = await asyncio.to_thread(_run)
        except CancellationError:
            raise
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            code = "protocol_blocked"
            stage = "protocol"
            low = msg.lower()
            if "过盾" in msg or "captcha" in low or "turnstile" in low:
                code, stage = "captcha_fail", "captcha"
            elif "验证码" in msg or "mail" in low or "email" in low and "code" in low:
                code, stage = "mail_timeout", "mail"
            raise ProviderError(code, message=msg, stage=stage, detail=msg) from e
        finally:
            if inbox is not None:
                try:
                    await ctx.mail.close(inbox)
                except Exception:
                    pass

        entry = dict(info.get("auth_entry") or {})
        secrets_out = {
            "password": password,
            "sso": info.get("sso") or "",
            "access_token": entry.get("access_token")
            or entry.get("token")
            or "",
            "refresh_token": entry.get("refresh_token") or "",
            "id_token": entry.get("id_token") or "",
            "auth_key": info.get("auth_key") or "",
        }
        # token_to_auth_entry 字段可能不同，尽量兼容
        if not secrets_out["access_token"] and isinstance(entry, dict):
            secrets_out["access_token"] = str(entry.get("access_token") or "")

        return RegisterResult(
            ok=True,
            email=email,
            account_profile={
                "source": "xai-live",
                "auth_key": info.get("auth_key"),
                "create_account_http": info.get("create_account_http"),
                "access_token_present": info.get("access_token_present"),
                "refresh_token_present": info.get("refresh_token_present"),
            },
            secrets=secrets_out,
            message="xAI 注册成功（含 SSO 与 OAuth 导出）",
            raw={
                "token_summary": info.get("token"),
                "signup_error": info.get("signup_error"),
            },
        )

    async def relogin(self, ctx: JobContext, account: dict[str, Any]) -> RegisterResult:
        """密码重登 + SSO→OAuth。"""
        dry = bool(ctx.input.get("dry_run", True))
        email = str(account.get("email") or ctx.input.get("email") or "").strip().lower()
        password = str(account.get("password") or ctx.input.get("password") or "")
        proxy = str(ctx.input.get("proxy") or account.get("proxy") or "")

        if not email or not password:
            raise ProviderError(
                "validation_error",
                message="重登需要 email 与 password",
                stage="probe",
            )

        await ctx.check_cancel_async()
        if dry:
            await ctx.progress("relogin", "演练重登")
            await ctx.captcha.solve(
                CaptchaChallenge(
                    kind="turnstile",
                    website_url="https://accounts.x.ai/sign-in?redirect=grok-com",
                    website_key="0xDRY",
                )
            )
            return RegisterResult(
                ok=True,
                email=email,
                message="演练重登成功",
                secrets={"password": password, "sso": "dry-run-sso"},
                raw={"dry_run": True},
            )

        loop = asyncio.get_running_loop()
        progress, check_cancel = _bridge_callbacks(ctx, loop)

        def _run() -> dict[str, Any]:
            return live_relogin(
                email=email,
                password=password,
                captcha_solver=ctx.captcha,
                proxy=proxy,
                progress=progress,
                check_cancel=check_cancel,
            )

        try:
            info = await asyncio.to_thread(_run)
        except CancellationError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ProviderError(
                "protocol_blocked",
                message=f"重登失败: {e}",
                stage="protocol",
                detail=str(e),
            ) from e

        entry = dict(info.get("auth_entry") or {})
        return RegisterResult(
            ok=True,
            email=email,
            account_profile={
                "source": "xai-relogin",
                "auth_key": info.get("auth_key"),
                "access_token_present": info.get("access_token_present"),
            },
            secrets={
                "password": password,
                "sso": info.get("sso") or "",
                "refresh_token": entry.get("refresh_token") or "",
                "access_token": entry.get("access_token") or "",
                "auth_key": info.get("auth_key") or "",
            },
            message="重登成功（含 OAuth 导出）",
            raw={"auth_key": info.get("auth_key")},
        )

    async def check_alive(self, ctx: JobContext, account: dict[str, Any]) -> dict[str, Any]:
        """测活：dry_run 直接 active；live 检查是否持有 refresh/sso 字段。"""
        dry = bool(ctx.input.get("dry_run", True))
        email = account.get("email")
        if dry:
            return {"ok": True, "email": email, "status": "active", "dry_run": True}
        has_cred = bool(account.get("sso") or account.get("refresh_token"))
        return {
            "ok": has_cred,
            "email": email,
            "status": "active" if has_cred else "unknown",
            "message": "live 深度测活未接模型 API，仅检查本地凭证字段",
        }
