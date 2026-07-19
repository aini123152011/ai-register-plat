"""FastAPI 应用工厂与路由。

Phase 3：默认启用管理员 Session 鉴权；测试可 auth_disabled=True。
"""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from rmf_api.auth import SessionManager, hash_password, verify_password
from rmf_api.schemas import (
    CreateJobRequest,
    ErrorBody,
    ErrorResponse,
    HealthResponse,
    JobEventResponse,
    JobResponse,
    ProviderInfo,
)
from rmf_api.settings import Settings
from rmf_captcha import CaptchaRouter, CaptchaSettings, build_captcha_solver
from rmf_core.errors import NotFoundError, RmfError, ValidationAppError
from rmf_core.models import Job, JobEvent, JobSpec, JobType
from rmf_core.registry import ProviderRegistry, get_default_registry
from rmf_core.runtime import JobRunner
from rmf_mail import MailSettings, build_mail_provider
from rmf_proxy import ProxySettings, build_proxy_pool
from rmf_store.sqlite_store import SqliteStore
from rmf_remote import (
    build_export_zip,
    normalize_cpa_config,
    normalize_grok2api_config,
    sync_remote_status,
    test_cpa,
    test_grok2api_login,
    upload_cpa_accounts,
    upload_grok2api_accounts,
)


def _job_to_resp(job: Job) -> JobResponse:
    """领域 Job 转响应模型。"""
    return JobResponse(
        id=job.id,
        provider_id=job.provider_id,
        type=str(job.type),
        status=str(job.status),
        stage=job.stage,
        message=job.message,
        priority=job.priority,
        attempt=job.attempt,
        input=job.input,
        result=job.result,
        error_code=job.error_code,
        idempotency_key=job.idempotency_key,
        worker_id=job.worker_id,
        cancel_requested=job.cancel_requested,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _event_to_resp(ev: JobEvent) -> JobEventResponse:
    """事件转响应。"""
    return JobEventResponse(
        id=ev.id,
        job_id=ev.job_id,
        ts=ev.ts,
        stage=ev.stage,
        level=ev.level,
        message=ev.message,
        data=ev.data,
    )


def _captcha_from_settings(settings: Settings):
    """根据 API Settings 装配 CaptchaSolver。"""
    cs = CaptchaSettings(
        mode=settings.captcha_mode,
        url=settings.captcha_url,
        fleet_urls=settings.captcha_fleet_urls,
        vendor_key=settings.captcha_vendor_key,
        vendor_endpoint=settings.captcha_vendor_endpoint,
    )
    return build_captcha_solver(cs)


def _session_secret(settings: Settings) -> str:
    """解析 session HMAC 密钥。"""
    if settings.session_secret.strip():
        return settings.session_secret.strip()
    material = (settings.secrets_key or "rmf-dev-session").encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def create_app(
    *,
    settings: Settings | None = None,
    registry: ProviderRegistry | None = None,
    ensure_demo: bool = True,
    captcha=None,
) -> FastAPI:
    """创建 FastAPI 应用。

    参数:
        settings: 可选配置；默认从环境加载。
        registry: 可选 Provider 表；默认全局表。
        ensure_demo: 是否自动注册 DemoProvider。
        captcha: 可选注入 CaptchaSolver（测试用）。
    """
    settings = settings or Settings()
    registry = registry or get_default_registry()

    if ensure_demo:
        from rmf_provider_demo import DemoProvider

        if "demo" not in registry.ids():
            registry.register(DemoProvider())

    try:
        from rmf_provider_xai import XaiProvider

        if "xai" not in registry.ids():
            registry.register(XaiProvider())
    except ImportError:
        pass

    store = SqliteStore(settings.database_path, secrets_key=settings.secrets_key or None)
    captcha_solver = captcha if captcha is not None else _captcha_from_settings(settings)
    mail_provider = build_mail_provider(
        MailSettings(
            mode=settings.mail_mode,
            provider=settings.mail_provider,
            api_key=settings.mail_api_key,
            base_url=settings.mail_base_url,
            domain=settings.mail_domain,
        )
    )
    proxy_pool = build_proxy_pool(
        ProxySettings(
            mode=settings.proxy_mode,
            urls=settings.proxy_urls,
            strategy=settings.proxy_strategy,
        )
    )
    async def auto_upload_hook(job, result, account_id):
        """注册成功后按配置自动上传到 CPA 或 Grok2API。"""
        if str(job.type) != "register" or not result.email or not result.secrets:
            return None
        backend = await store.get_setting("remote_backend", "none")
        backend = str(backend or "none").lower()
        if backend not in {"cpa", "grok2api"}:
            return None
        accounts = await store.get_accounts_with_secrets(emails=[result.email], limit=5)
        if not accounts:
            return {"auto_upload": {"ok": False, "error": "账号未找到 secrets"}}
        if backend == "cpa":
            cfg = await store.get_setting("cpa_config", {}) or {}
            if not (isinstance(cfg, dict) and cfg.get("base_url") and cfg.get("management_key")):
                return None
            if not cfg.get("auto_upload_after_register"):
                return None
            up = await asyncio.to_thread(upload_cpa_accounts, cfg, accounts)
            return {"auto_upload": {"backend": "cpa", **{k: up.get(k) for k in ("ok", "uploaded", "files", "error")}}}
        cfg = await store.get_setting("grok2api_config", {}) or {}
        if not (isinstance(cfg, dict) and cfg.get("base_url") and cfg.get("username") and cfg.get("password")):
            return None
        if not cfg.get("auto_upload_after_register"):
            return None
        up = await asyncio.to_thread(upload_grok2api_accounts, cfg, accounts)
        return {"auto_upload": {"backend": "grok2api", **{k: up.get(k) for k in ("ok", "uploaded", "files", "error", "http_status")}}}

    runner = JobRunner(
        jobs=store,
        accounts=store,
        registry=registry,
        captcha=captcha_solver,
        mail=mail_provider,
        proxy=proxy_pool,
        worker_id=settings.worker_id,
        poll_interval=settings.poll_interval,
        post_success_hooks=[auto_upload_hook],
    )
    sessions = SessionManager(secret=_session_secret(settings))
    worker_task: asyncio.Task[None] | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """应用生命周期：连接数据库、引导管理员、启动 worker。"""
        nonlocal worker_task
        await store.connect()
        # 引导管理员密码
        existing = await store.get_admin_password_hash()
        bootstrap = (settings.admin_bootstrap_password or "").strip()
        if bootstrap and (existing is None or settings.admin_force_reset):
            await store.set_admin_password_hash(hash_password(bootstrap))
        app.state.store = store
        app.state.registry = registry
        app.state.settings = settings
        app.state.runner = runner
        app.state.captcha = captcha_solver
        app.state.sessions = sessions
        if settings.worker_embedded:
            worker_task = asyncio.create_task(runner.run_forever(), name="rmf-worker")
        yield
        runner.stop()
        if worker_task is not None:
            try:
                await asyncio.wait_for(worker_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                worker_task.cancel()
        await store.close()

    app = FastAPI(
        title="Register Machine Framework",
        version="0.3.0",
        description="通用注册机框架 API（Phase 3 鉴权 + 加密 secrets）",
        lifespan=lifespan,
    )

    def _auth_enabled() -> bool:
        return not bool(settings.auth_disabled)

    async def require_admin(request: Request) -> dict[str, Any]:
        """依赖：要求已登录管理员。"""
        if not _auth_enabled():
            return {"sub": "dev", "auth_disabled": True}
        token = request.cookies.get(sessions.cookie_name)
        if not token:
            auth = request.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                token = auth[7:].strip()
        payload = sessions.verify(token)
        if not payload:
            raise ValidationAppError("未登录或会话已过期")
        return payload

    @app.exception_handler(ValidationAppError)
    async def _validation_handler(_: Request, exc: ValidationAppError) -> JSONResponse:
        """校验/鉴权错误 → 400（未登录统一 401 更佳，此处保持简单 401）。"""
        msg = str(exc)
        status = 401 if ("未登录" in msg or "会话" in msg) else 400
        code = "unauthorized" if status == 401 else "validation_error"
        body = ErrorResponse(error=ErrorBody(code=code, message=msg))
        return JSONResponse(status_code=status, content=body.model_dump())

    @app.exception_handler(NotFoundError)
    async def _not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
        """不存在 → 404。"""
        body = ErrorResponse(error=ErrorBody(code="not_found", message=str(exc)))
        return JSONResponse(status_code=404, content=body.model_dump())

    @app.exception_handler(RmfError)
    async def _rmf_handler(_: Request, exc: RmfError) -> JSONResponse:
        """其它框架错误 → 400。"""
        body = ErrorResponse(error=ErrorBody(code="rmf_error", message=str(exc)))
        return JSONResponse(status_code=400, content=body.model_dump())

    # ---- 公开 ----
    @app.get("/api/v1/system/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        """健康检查（公开）。"""
        return HealthResponse(
            ok=True,
            service="rmf-api",
            providers=registry.ids(),
            database=str(settings.database_path),
            worker_embedded=settings.worker_embedded,
        )

    @app.get("/api/v1/system/auth")
    async def auth_status(request: Request) -> dict[str, Any]:
        """鉴权状态（公开摘要）。"""
        enabled = _auth_enabled()
        has_admin = bool(await store.get_admin_password_hash())
        logged_in = False
        if enabled:
            token = request.cookies.get(sessions.cookie_name)
            logged_in = sessions.verify(token) is not None
        return {
            "auth_enabled": enabled,
            "admin_configured": has_admin,
            "logged_in": logged_in or (not enabled),
        }

    @app.post("/api/v1/auth/login")
    async def login(request: Request, response: Response) -> dict[str, Any]:
        """管理员登录。"""
        if not _auth_enabled():
            return {"ok": True, "auth_disabled": True}
        try:
            body = await request.json()
        except Exception:
            body = {}
        password = str((body or {}).get("password") or "")
        stored = await store.get_admin_password_hash()
        if not stored:
            raise ValidationAppError(
                "管理员未初始化：请设置 RMF_ADMIN_BOOTSTRAP_PASSWORD 后重启"
            )
        if not verify_password(password, stored):
            raise ValidationAppError("密码错误")
        token = sessions.issue("admin")
        response.set_cookie(
            key=sessions.cookie_name,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=sessions.ttl_sec,
        )
        return {"ok": True}

    @app.post("/api/v1/auth/logout")
    async def logout(response: Response) -> dict[str, Any]:
        """退出登录。"""
        response.delete_cookie(sessions.cookie_name)
        return {"ok": True}

    # ---- 需登录 ----
    @app.get("/api/v1/system/captcha")
    async def captcha_status(_user=Depends(require_admin)) -> dict[str, Any]:
        """Captcha 后端状态。"""
        h = await captcha_solver.health()
        backends: list[dict[str, Any]] = []
        if isinstance(captcha_solver, CaptchaRouter):
            backends = await captcha_solver.backends_status()
        return {
            "ok": h.ok,
            "router_id": h.backend_id,
            "message": h.message,
            "mode": settings.captcha_mode,
            "backends": backends,
        }

    @app.get("/api/v1/system/mail")
    async def mail_status(_user=Depends(require_admin)) -> dict[str, Any]:
        """邮箱配置摘要（不含密钥明文）。"""
        return {
            "mode": settings.mail_mode,
            "provider": settings.mail_provider,
            "base_url": settings.mail_base_url,
            "domain": settings.mail_domain,
            "api_key_configured": bool(settings.mail_api_key),
        }

    @app.get("/api/v1/system/proxy")
    async def proxy_status(_user=Depends(require_admin)) -> dict[str, Any]:
        """代理配置摘要。"""
        n = 0
        if settings.proxy_urls.strip():
            n = len(
                [u for u in settings.proxy_urls.replace(";", ",").split(",") if u.strip()]
            )
        return {
            "mode": settings.proxy_mode,
            "strategy": settings.proxy_strategy,
            "url_count": n,
        }

    @app.get("/api/v1/providers", response_model=list[ProviderInfo])
    async def list_providers(_user=Depends(require_admin)) -> list[ProviderInfo]:
        """列出已加载 Provider。"""
        out: list[ProviderInfo] = []
        for p in registry.list():
            out.append(
                ProviderInfo(
                    id=p.id,
                    display_name=p.display_name,
                    capabilities=sorted(p.capabilities),
                    input_schema=p.input_schema(),
                    export_profiles=p.export_profiles(),
                )
            )
        return out

    @app.get("/api/v1/jobs", response_model=list[JobResponse])
    async def list_jobs(
        status: str | None = None,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
        _user=Depends(require_admin),
    ) -> list[JobResponse]:
        """任务列表。"""
        jobs = await store.list_jobs(
            status=status,
            provider_id=provider,
            limit=limit,
            offset=offset,
        )
        return [_job_to_resp(j) for j in jobs]


    @app.post("/api/v1/jobs/batch")
    async def create_jobs_batch(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """批量创建任务。

        body: { provider, type, count?, inputs?: [obj], base_input?, priority? }
        - count + base_input: 复制 count 份
        - inputs: 每项一个任务 input
        """
        body = await request.json()
        provider = str((body or {}).get("provider") or "").strip()
        jtype = str((body or {}).get("type") or "register").strip()
        registry.get(provider)
        try:
            job_type = JobType(jtype)
        except ValueError as e:
            raise ValidationAppError(f"不支持的任务类型: {jtype}") from e
        priority = int((body or {}).get("priority") or 100)
        inputs = (body or {}).get("inputs")
        jobs_out: list[dict[str, Any]] = []
        if isinstance(inputs, list) and inputs:
            payload_inputs = [x if isinstance(x, dict) else {} for x in inputs[:200]]
        else:
            count = max(1, min(100, int((body or {}).get("count") or 1)))
            base_input = (body or {}).get("base_input") or (body or {}).get("input") or {}
            if not isinstance(base_input, dict):
                base_input = {}
            payload_inputs = [dict(base_input) for _ in range(count)]
        for idx, inp in enumerate(payload_inputs):
            job = await store.enqueue(
                JobSpec(
                    provider=provider,
                    type=job_type,
                    input=inp,
                    priority=priority,
                    idempotency_key=(f"{(body or {}).get('idempotency_prefix')}-{idx}" if (body or {}).get("idempotency_prefix") else None),
                )
            )
            jobs_out.append({"id": job.id, "status": str(job.status)})
        return {"ok": True, "count": len(jobs_out), "jobs": jobs_out}

    @app.post("/api/v1/jobs", response_model=JobResponse)
    async def create_job(
        body: CreateJobRequest, _user=Depends(require_admin)
    ) -> JobResponse:
        """创建任务并入队。"""
        registry.get(body.provider)
        try:
            job_type = JobType(body.type)
        except ValueError as e:
            raise ValidationAppError(f"不支持的任务类型: {body.type}") from e

        job = await store.enqueue(
            JobSpec(
                provider=body.provider,
                type=job_type,
                input=body.input or {},
                idempotency_key=body.idempotency_key,
                priority=body.priority,
            )
        )
        return _job_to_resp(job)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobResponse)
    async def get_job(job_id: str, _user=Depends(require_admin)) -> JobResponse:
        """查询任务。"""
        job = await store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"任务不存在: {job_id}")
        return _job_to_resp(job)

    @app.get("/api/v1/jobs/{job_id}/events", response_model=list[JobEventResponse])
    async def get_job_events(
        job_id: str, _user=Depends(require_admin)
    ) -> list[JobEventResponse]:
        """查询任务事件。"""
        job = await store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"任务不存在: {job_id}")
        events = await store.list_events(job_id)
        return [_event_to_resp(e) for e in events]

    @app.post("/api/v1/jobs/{job_id}/cancel", response_model=JobResponse)
    async def cancel_job(job_id: str, _user=Depends(require_admin)) -> JobResponse:
        """请求取消任务（queued 立即 cancelled；running 协作式停止）。"""
        job = await store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"任务不存在: {job_id}")
        st = str(job.status)
        if st in {"succeeded", "failed", "cancelled"}:
            return _job_to_resp(job)
        if st == "queued":
            await store.cancel(job_id, message="管理员取消（排队中）")
        else:
            await store.request_cancel(job_id)
        job2 = await store.get_job(job_id)
        assert job2 is not None
        return _job_to_resp(job2)

    @app.get("/api/v1/accounts")
    async def list_accounts(
        provider: str | None = None,
        limit: int = 100,
        offset: int = 0,
        _user=Depends(require_admin),
    ) -> list[dict[str, Any]]:
        """账号列表（不含 secrets 明文）。"""
        return await store.list_accounts(
            provider_id=provider, limit=limit, offset=offset
        )

    @app.get("/api/v1/accounts/{account_id}")
    async def get_account(
        account_id: str,
        include_secrets: bool = False,
        _user=Depends(require_admin),
    ) -> dict[str, Any]:
        """账号详情；include_secrets=1 时解密返回。"""
        acc = await store.get_account(account_id, include_secrets=include_secrets)
        if acc is None:
            raise NotFoundError(f"账号不存在: {account_id}")
        return acc


    @app.get("/api/v1/integrations/cpa")
    async def get_cpa_config(_user=Depends(require_admin)) -> dict[str, Any]:
        """读取 CPA 配置（密钥脱敏）。"""
        raw = await store.get_setting("cpa_config", {}) or {}
        cfg = normalize_cpa_config(raw if isinstance(raw, dict) else {})
        key_set = bool(cfg.get("management_key"))
        cfg["management_key_set"] = key_set
        cfg["management_key"] = "********" if key_set else ""
        return {"ok": True, "config": cfg}

    @app.put("/api/v1/integrations/cpa")
    async def put_cpa_config(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """保存 CPA 配置。"""
        body = await request.json()
        prev = await store.get_setting("cpa_config", {}) or {}
        if not isinstance(prev, dict):
            prev = {}
        patch = dict(body or {})
        key = str(patch.get("management_key") or "")
        if (not key.strip()) or set(key.strip()) <= {"*"} or key.strip() == "********":
            patch["management_key"] = prev.get("management_key") or ""
        merged = {**prev, **patch}
        cfg = normalize_cpa_config(merged)
        await store.set_setting("cpa_config", cfg)
        out = dict(cfg)
        out["management_key_set"] = bool(cfg.get("management_key"))
        out["management_key"] = "********" if out["management_key_set"] else ""
        return {"ok": True, "config": out}

    @app.post("/api/v1/integrations/cpa/test")
    async def post_cpa_test(_user=Depends(require_admin)) -> dict[str, Any]:
        """测试 CPA 连通。"""
        raw = await store.get_setting("cpa_config", {}) or {}
        try:
            result = await asyncio.to_thread(test_cpa, raw if isinstance(raw, dict) else {})
        except Exception as e:  # noqa: BLE001
            raise ValidationAppError(str(e)) from e
        return result

    @app.post("/api/v1/integrations/cpa/upload")
    async def post_cpa_upload(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """上传选中账号到 CPA。"""
        body = await request.json()
        emails = body.get("emails") if isinstance(body, dict) else None
        limit = int((body or {}).get("limit") or 200)
        provider = (body or {}).get("provider") or "xai"
        raw = await store.get_setting("cpa_config", {}) or {}
        accounts = await store.get_accounts_with_secrets(
            emails=emails if isinstance(emails, list) else None,
            provider_id=provider,
            limit=limit,
        )
        try:
            result = await asyncio.to_thread(
                upload_cpa_accounts,
                raw if isinstance(raw, dict) else {},
                accounts,
            )
        except Exception as e:  # noqa: BLE001
            raise ValidationAppError(str(e)) from e
        return result

    @app.get("/api/v1/integrations/grok2api")
    async def get_g2a_config(_user=Depends(require_admin)) -> dict[str, Any]:
        """读取 Grok2API 配置（密码脱敏）。"""
        raw = await store.get_setting("grok2api_config", {}) or {}
        cfg = normalize_grok2api_config(raw if isinstance(raw, dict) else {})
        pwd_set = bool(cfg.get("password"))
        cfg["password_set"] = pwd_set
        cfg["password"] = "********" if pwd_set else ""
        return {"ok": True, "config": cfg}

    @app.put("/api/v1/integrations/grok2api")
    async def put_g2a_config(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """保存 Grok2API 配置。"""
        body = await request.json()
        prev = await store.get_setting("grok2api_config", {}) or {}
        if not isinstance(prev, dict):
            prev = {}
        patch = dict(body or {})
        pwd = str(patch.get("password") or "")
        if (not pwd.strip()) or set(pwd.strip()) <= {"*"} or pwd.strip() == "********":
            patch["password"] = prev.get("password") or ""
        merged = {**prev, **patch}
        cfg = normalize_grok2api_config(merged)
        await store.set_setting("grok2api_config", cfg)
        out = dict(cfg)
        out["password_set"] = bool(cfg.get("password"))
        out["password"] = "********" if out["password_set"] else ""
        return {"ok": True, "config": out}

    @app.post("/api/v1/integrations/grok2api/test")
    async def post_g2a_test(_user=Depends(require_admin)) -> dict[str, Any]:
        """测试 Grok2API 登录。"""
        raw = await store.get_setting("grok2api_config", {}) or {}
        try:
            result = await asyncio.to_thread(
                test_grok2api_login, raw if isinstance(raw, dict) else {}
            )
        except Exception as e:  # noqa: BLE001
            raise ValidationAppError(str(e)) from e
        return result

    @app.post("/api/v1/integrations/grok2api/upload")
    async def post_g2a_upload(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """上传选中账号到 Grok2API。"""
        body = await request.json()
        emails = body.get("emails") if isinstance(body, dict) else None
        limit = int((body or {}).get("limit") or 200)
        provider = (body or {}).get("provider") or "xai"
        raw = await store.get_setting("grok2api_config", {}) or {}
        accounts = await store.get_accounts_with_secrets(
            emails=emails if isinstance(emails, list) else None,
            provider_id=provider,
            limit=limit,
        )
        try:
            result = await asyncio.to_thread(
                upload_grok2api_accounts,
                raw if isinstance(raw, dict) else {},
                accounts,
            )
        except Exception as e:  # noqa: BLE001
            raise ValidationAppError(str(e)) from e
        return result

    @app.get("/api/v1/integrations/remote-backend")
    async def get_remote_backend(_user=Depends(require_admin)) -> dict[str, Any]:
        """当前远端优先后端。"""
        backend = await store.get_setting("remote_backend", "none")
        return {
            "ok": True,
            "backend": backend or "none",
            "options": ["none", "cpa", "grok2api"],
        }

    @app.put("/api/v1/integrations/remote-backend")
    async def put_remote_backend(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """设置远端优先后端。"""
        body = await request.json()
        backend = str((body or {}).get("backend") or "none").strip().lower()
        if backend not in {"none", "cpa", "grok2api"}:
            raise ValidationAppError("backend 必须是 none / cpa / grok2api")
        await store.set_setting("remote_backend", backend)
        return {"ok": True, "backend": backend}


    @app.post("/api/v1/integrations/remote-status")
    async def post_remote_status(request: Request, _user=Depends(require_admin)) -> dict[str, Any]:
        """拉取远端状态并写回本地账号 remote_status。"""
        body = await request.json()
        backend = str((body or {}).get("backend") or "").strip().lower()
        if not backend or backend == "auto":
            backend = str(await store.get_setting("remote_backend", "none") or "none")
        mode = str((body or {}).get("mode") or "problems")
        cpa_cfg = await store.get_setting("cpa_config", {}) or {}
        g2a_cfg = await store.get_setting("grok2api_config", {}) or {}
        try:
            synced = await asyncio.to_thread(
                sync_remote_status,
                backend=backend,
                cpa_config=cpa_cfg if isinstance(cpa_cfg, dict) else {},
                grok2api_config=g2a_cfg if isinstance(g2a_cfg, dict) else {},
                mode=mode,
            )
        except Exception as e:  # noqa: BLE001
            raise ValidationAppError(str(e)) from e
        written = await store.apply_remote_status_rows(
            synced.get("rows") or [],
            backend=str(synced.get("backend") or backend),
        )
        out = {k: v for k, v in synced.items() if k != "rows"}
        out["local_matched"] = written
        return out

    @app.post("/api/v1/exports/zip")
    async def export_zip(request: Request, _user=Depends(require_admin)):
        """导出选中账号为 ZIP（auth_files + sso_list）。"""
        from fastapi.responses import Response

        body = await request.json()
        emails = body.get("emails") if isinstance(body, dict) else None
        provider = (body or {}).get("provider")
        limit = int((body or {}).get("limit") or 500)
        include_auth = bool((body or {}).get("include_auth", True))
        include_sso = bool((body or {}).get("include_sso", True))
        accounts = await store.get_accounts_with_secrets(
            emails=emails if isinstance(emails, list) else None,
            provider_id=provider,
            limit=limit,
        )
        if not accounts:
            raise ValidationAppError("没有可导出的账号")
        data = await asyncio.to_thread(
            build_export_zip,
            accounts,
            include_auth=include_auth,
            include_sso=include_sso,
        )
        return Response(
            content=data,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="rmf-export.zip"',
            },
        )

    # 管理台静态资源
    # app.py 位于 packages/rmf_api/rmf_api/ → parents[3] = register-machine
    from pathlib import Path

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    _here = Path(__file__).resolve()
    web_candidates = [
        _here.parents[3] / "web" / "admin",
        _here.parents[2] / "web" / "admin",
        Path.cwd() / "web" / "admin",
    ]
    web_dir = next((p for p in web_candidates if p.is_dir()), None)

    if web_dir is not None:
        assets = web_dir / "assets"
        if assets.is_dir():
            app.mount(
                "/admin/assets",
                StaticFiles(directory=str(assets)),
                name="admin-assets",
            )

        @app.get("/admin")
        @app.get("/admin/")
        async def admin_index() -> FileResponse:
            """管理台首页。"""
            return FileResponse(web_dir / "index.html")

    return app