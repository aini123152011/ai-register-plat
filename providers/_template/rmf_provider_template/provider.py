"""模板 Provider — 复制本目录为 providers/<id>/ 并改名。"""

from __future__ import annotations
from typing import Any
from rmf_core.models import RegisterResult
from rmf_core.provider import JobContext

class TemplateProvider:
    """示例站点插件。"""
    id = "template"
    display_name = "模板站点"
    capabilities = {"register"}

    def input_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"dry_run": {"type": "boolean", "default": True}}}

    def export_profiles(self) -> list[str]:
        return []

    async def probe(self, ctx: JobContext) -> dict[str, Any]:
        return {"ok": True}

    async def register(self, ctx: JobContext) -> RegisterResult:
        await ctx.progress("protocol", "实现你的注册逻辑")
        return RegisterResult(ok=True, email="user@example.com", message="template ok")

    async def relogin(self, ctx: JobContext, account: dict[str, Any]) -> RegisterResult:
        return RegisterResult(ok=False, message="未实现")

    async def check_alive(self, ctx: JobContext, account: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "status": "unknown"}
