"""Demo Provider：模拟注册各阶段，验证 Job / Captcha / Mail 端口串联。"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from rmf_core.models import RegisterResult
from rmf_core.ports.captcha import CaptchaChallenge
from rmf_core.provider import JobContext


class DemoProvider:
    """演示用注册机插件。

    不访问外网；走假 captcha / mail，产出假账号结果。
    """

    id = "demo"
    display_name = "演示注册机"
    capabilities = {"register", "relogin", "alive_check"}

    def input_schema(self) -> dict[str, Any]:
        """返回演示注册表单 schema。"""
        return {
            "type": "object",
            "properties": {
                "email_prefix": {
                    "type": "string",
                    "title": "邮箱前缀",
                    "default": "user",
                },
                "delay_ms": {
                    "type": "integer",
                    "title": "每阶段延迟毫秒",
                    "default": 50,
                    "minimum": 0,
                    "maximum": 5000,
                },
            },
            "additionalProperties": True,
        }

    def export_profiles(self) -> list[str]:
        """演示导出配置名。"""
        return ["demo_raw"]

    async def probe(self, ctx: JobContext) -> dict[str, Any]:
        """探测：检查 captcha 健康。"""
        health = await ctx.captcha.health()
        return {"captcha_ok": health.ok, "backend_id": health.backend_id}

    async def register(self, ctx: JobContext) -> RegisterResult:
        """模拟完整注册阶段并返回成功结果。"""
        delay_ms = int(ctx.input.get("delay_ms") or 50)
        delay = max(0, delay_ms) / 1000.0
        prefix = str(ctx.input.get("email_prefix") or "user")

        await ctx.check_cancel_async()
        await ctx.progress("probe", "探测依赖")
        probe = await self.probe(ctx)
        if not probe.get("captcha_ok"):
            from rmf_core.errors import ProviderError

            raise ProviderError(
                "captcha_fail",
                message="演示环境验证码后端不可用",
                stage="probe",
            )
        await asyncio.sleep(delay)

        await ctx.check_cancel_async()
        await ctx.progress("captcha", "求解演示验证码")
        token = await ctx.captcha.solve(
            CaptchaChallenge(
                kind="turnstile",
                website_url="https://example.test/sign-up",
                website_key="0xDEMO_SITEKEY_NOT_REAL",
            )
        )
        await ctx.jobs.append_event(
            ctx.job_id,
            stage="captcha",
            message="验证码完成",
            data={"backend_id": token.backend_id, "elapsed_ms": token.elapsed_ms},
        )
        await asyncio.sleep(delay)

        await ctx.check_cancel_async()
        await ctx.progress("mail", "创建演示邮箱并收信")
        inbox = await ctx.mail.create_inbox()
        code = await ctx.mail.wait_code(inbox)
        await ctx.mail.close(inbox)
        await asyncio.sleep(delay)

        await ctx.check_cancel_async()
        await ctx.progress("protocol", "模拟协议注册")
        await asyncio.sleep(delay)

        await ctx.check_cancel_async()
        await ctx.progress("export", "整理导出字段")
        email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.test"
        return RegisterResult(
            ok=True,
            email=email,
            account_profile={"source": "demo", "mail_code_len": len(code)},
            secrets={"password": "demo-password-not-for-production"},
            message="演示注册成功",
            raw={"token_prefix": token.token[:12], "inbox": inbox.address},
        )

    async def relogin(self, ctx: JobContext, account: dict[str, Any]) -> RegisterResult:
        """模拟重登。"""
        await ctx.progress("relogin", "演示重登")
        email = str(account.get("email") or f"relogin-{uuid.uuid4().hex[:6]}@example.test")
        await asyncio.sleep(0.05)
        return RegisterResult(ok=True, email=email, message="演示重登成功")

    async def check_alive(self, ctx: JobContext, account: dict[str, Any]) -> dict[str, Any]:
        """模拟测活。"""
        _ = ctx
        return {"ok": True, "email": account.get("email"), "status": "active"}
