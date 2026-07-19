"""xAI 真实注册 / 重登协议流水线（同步，供 asyncio.to_thread 调用）。

编排顺序与旧 grok_build_adapter 对齐：
先过盾 → 发邮箱码 → 收码 → 校验 → create_account → 取 SSO → device flow 导出。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable

from rmf_provider_xai.captcha_bridge import RmfCaptchaBridge
from rmf_provider_xai.paths import ensure_legacy_imports


ProgressFn = Callable[[str, str], None]
CancelFn = Callable[[], None]


def _norm_code(code: str) -> str:
    """规范化邮箱验证码。"""
    return str(code or "").strip().upper().replace(" ", "").replace("-", "")


def live_register(
    *,
    email: str,
    password: str,
    captcha_solver: Any,
    proxy: str = "",
    signup_url: str = "https://accounts.x.ai/sign-up?redirect=grok-com",
    mail_code: str | None = None,
    wait_mail_code: Callable[[], str] | None = None,
    progress: ProgressFn | None = None,
    check_cancel: CancelFn | None = None,
) -> dict[str, Any]:
    """执行完整 live 注册并返回 SSO / OAuth 凭证字典。

    参数:
        email/password: 账号凭证。
        captcha_solver: RMF CaptchaSolver。
        proxy: 协议 HTTP 代理。
        signup_url: 注册页。
        mail_code: 若已有验证码可直接传入。
        wait_mail_code: 无 mail_code 时用于阻塞等待验证码的回调。
        progress: (stage, message) 进度回调。
        check_cancel: 协作取消检查。

    返回:
        含 email、password、sso、auth_entry、token 摘要等字段。
    """

    def prog(stage: str, message: str) -> None:
        if progress:
            progress(stage, message)

    def cancel() -> None:
        if check_cancel:
            check_cancel()

    ensure_legacy_imports()
    from xconsole_client import XConsoleAuthClient
    from xconsole_client import config as C

    bridge = RmfCaptchaBridge(captcha_solver)
    email = str(email or "").strip().lower()
    password = str(password or "")
    if not email or not password:
        raise ValueError("email/password 必填")

    prog("probe", "访问注册页")
    cancel()
    client = XConsoleAuthClient(debug=True, proxy=proxy or "", signup_url=signup_url)
    client.visit_home()
    cancel()
    client.load_signup_page()
    sitekey = str(
        getattr(client, "turnstile_sitekey", None) or C.TURNSTILE_SITEKEY or ""
    ).strip()
    website_url = (getattr(client, "signup_url", None) or signup_url or "").strip()
    if not sitekey:
        raise RuntimeError("无法获取 Turnstile sitekey")

    def solve(url: str) -> str:
        cancel()
        prog("captcha", f"求解 Turnstile: {url[:48]}...")
        token = bridge.solve_turnstile(url, sitekey, proxy=None)
        if not token:
            raise RuntimeError("过盾返回空 token")
        return token

    # 1) 先过盾（旧逻辑：慢步骤在发信前）
    try:
        turnstile = solve(website_url)
    except Exception as first_err:
        alt = "https://accounts.x.ai/sign-up?redirect=cloud-console"
        if website_url.rstrip("/") == alt.rstrip("/"):
            alt = "https://accounts.x.ai/sign-up?redirect=grok-com"
        prog("captcha", f"首轮过盾失败，重试 {alt}")
        try:
            turnstile = solve(alt)
            website_url = alt
        except Exception as second_err:
            raise RuntimeError(
                f"过盾失败: 首轮={first_err}; 重试={second_err}"
            ) from second_err

    cancel()
    prog("protocol", "校验密码")
    client.validate_password(email, password)

    cancel()
    prog("mail", "发送邮箱验证码")
    send_res = client.create_email_validation_code(email)
    if hasattr(send_res, "ok") and send_res.ok is False:
        prog(
            "mail",
            f"发信返回 ok=False http={getattr(send_res, 'http_status', None)}",
        )

    code = _norm_code(mail_code or "")
    if not code:
        if wait_mail_code is None:
            raise RuntimeError("未提供邮箱验证码且无 wait_mail_code 回调")
        prog("mail", "等待邮箱验证码")
        code = _norm_code(wait_mail_code())
    if len(code) != 6:
        raise RuntimeError(f"验证码格式无效: {code!r}")

    create_attempts = 2
    res = None
    sc: list[str] = []
    rsc_body = ""
    signup_err: str | None = None
    http_status = 0

    for ca in range(1, create_attempts + 1):
        cancel()
        if ca > 1:
            prog("captcha", "create_account 失败，刷新过盾与邮箱码")
            turnstile = solve(website_url)
            client.create_email_validation_code(email)
            if wait_mail_code is None:
                raise RuntimeError("刷新验证码需要 wait_mail_code")
            # 等待新码：旧码可能已被用过
            time.sleep(1.5)
            code = _norm_code(wait_mail_code())
            if len(code) != 6:
                raise RuntimeError(f"刷新验证码无效: {code!r}")

        # 最多两轮收码 + verify；verify 失败再收一封
        verified = False
        for mail_try in range(1, 3):
            cancel()
            try:
                vres = client.verify_email_validation_code(email, code)
                vok = getattr(vres, "ok", None)
                prog("protocol", f"校验验证码 try={mail_try} ok={vok} code={code}")
                # ok=False 仍可能继续（历史行为），但 invalid 时优先刷新码
                if vok is False and mail_try < 2 and wait_mail_code is not None:
                    prog("mail", "验证码校验失败，重新发信收码")
                    client.create_email_validation_code(email)
                    time.sleep(1.5)
                    code = _norm_code(wait_mail_code())
                    continue
                verified = True
                break
            except Exception as v_err:  # noqa: BLE001
                prog("protocol", f"校验验证码异常 try={mail_try}: {v_err}")
                if mail_try < 2 and wait_mail_code is not None:
                    client.create_email_validation_code(email)
                    time.sleep(1.5)
                    code = _norm_code(wait_mail_code())
                    continue
                # 最后一搏仍 create
                verified = True
                break
        if not verified:
            raise RuntimeError(f"邮箱验证码无法通过校验 code={code!r}")

        prog("protocol", f"create_account 尝试 {ca}/{create_attempts} code={code}")
        res = client.create_account(
            email=email,
            given_name="User",
            family_name="Grok",
            password=password,
            email_validation_code=code,
            turnstile_token=turnstile,
            castle_request_token="",
            conversion_id=str(uuid.uuid4()),
        )
        sc = list(getattr(res, "set_cookies", None) or [])
        rsc_body = getattr(res, "rsc_body", "") or ""
        http_status = int(getattr(res, "http_status", 0) or 0)
        try:
            signup_err = client.extract_signup_error(rsc_body)
        except Exception:
            signup_err = None

        if http_status != 200:
            if http_status >= 500 and ca < create_attempts:
                continue
            raise RuntimeError(
                f"create_account 传输失败 HTTP={http_status} error={signup_err!r}"
            )

        if signup_err:
            recoverable = any(
                x in str(signup_err).lower()
                for x in ("turnstile", "rate_limited", "rate limit", "captcha")
            )
            if recoverable and ca < create_attempts:
                continue
            raise RuntimeError(f"create_account 被拒绝: {signup_err}")

        break

    prog("export", "提取 SSO")
    sso = _extract_sso(
        client=client,
        email=email,
        password=password,
        set_cookies=sc,
        rsc_body=rsc_body,
        bridge=bridge,
        progress=prog,
        check_cancel=cancel,
    )
    if not sso:
        raise RuntimeError(
            "SSO_COOKIE_MISSING：create_account 后未能取得 SSO "
            f"(HTTP={http_status}, signup_error={signup_err!r})"
        )

    prog("export", "SSO → OAuth device flow")
    auth_payload = _sso_to_auth(sso, email=email, proxy=proxy)
    return {
        "email": email,
        "password": password,
        "sso": sso,
        "create_account_http": http_status,
        "signup_error": signup_err,
        "auth_entry": auth_payload.get("entry") or {},
        "auth_key": auth_payload.get("key") or "",
        "access_token_present": bool(
            (auth_payload.get("token") or {}).get("access_token")
        ),
        "refresh_token_present": bool(
            (auth_payload.get("token") or {}).get("refresh_token")
        ),
        "token": {
            "access_token": ((auth_payload.get("token") or {}).get("access_token") or "")[
                :16
            ]
            + "...",
            "has_refresh": bool((auth_payload.get("token") or {}).get("refresh_token")),
            "has_id_token": bool((auth_payload.get("token") or {}).get("id_token")),
        },
    }


def _extract_sso(
    *,
    client: Any,
    email: str,
    password: str,
    set_cookies: list[str],
    rsc_body: str,
    bridge: RmfCaptchaBridge,
    progress: ProgressFn,
    check_cancel: CancelFn,
) -> str | None:
    """从 create_account 响应或 CreateSession 回落取得 SSO JWT。"""
    sso = None
    try:
        sso = client.fetch_sso_token(email=email, password=password, save=False, retries=4)
    except Exception as e:  # noqa: BLE001
        progress("export", f"fetch_sso_token 异常: {e}")

    if not sso:
        try:
            from xconsole_client.sso import (
                SSOExtractor,
                parse_sso_from_set_cookies,
                parse_sso_token_from_text,
            )

            sso = parse_sso_from_set_cookies(set_cookies) or parse_sso_token_from_text(
                rsc_body
            )
            if not sso and rsc_body:
                extractor = SSOExtractor(
                    transport_request=client._request,
                    base_headers=client._base_headers,
                    cookie_jar=client._t.cookies,
                    debug=True,
                )
                sso = extractor.extract(
                    rsc_body, email=email, password=password, save=False
                )
        except Exception as e:  # noqa: BLE001
            progress("export", f"SSO 解析失败: {e}")

    if sso:
        return sso

    # CreateSession 密码回落
    progress("export", "RSC 无 SSO，CreateSession 回落")
    time.sleep(2.0)
    signin_url = "https://accounts.x.ai/sign-in?redirect=grok-com"
    ensure_legacy_imports()
    from xconsole_client import config as C

    sitekey = str(
        getattr(client, "turnstile_sitekey", None) or C.TURNSTILE_SITEKEY or ""
    ).strip()
    for attempt in range(1, 3):
        check_cancel()
        try:
            turnstile = bridge.solve_turnstile(signin_url, sitekey, proxy=None)
            sso = client.obtain_session_via_password(
                email=email,
                password=password,
                turnstile_token=turnstile,
                referer=signin_url,
                retries=2 if attempt == 1 else 1,
            )
            if sso:
                return sso
        except Exception as e:  # noqa: BLE001
            progress("export", f"CreateSession 第{attempt}次失败: {e}")
            time.sleep(1.5)
    return None


def _sso_to_auth(sso: str, *, email: str, proxy: str = "") -> dict[str, Any]:
    """SSO cookie → device flow token → auth entry。

    ``sso_to_auth_json`` 通过环境变量读取代理（GROK2API_PROXY 等），
    真注册时必须把 job 代理注入，否则直连 auth.x.ai 会失败。
    """
    import os

    ensure_legacy_imports()
    import sso_to_auth_json as sso_import

    proxy = (proxy or "").strip()
    prev = {
        "GROK2API_PROXY": os.environ.get("GROK2API_PROXY"),
        "GROK2API_XAI_PROXY": os.environ.get("GROK2API_XAI_PROXY"),
        "HTTP_PROXY": os.environ.get("HTTP_PROXY"),
        "HTTPS_PROXY": os.environ.get("HTTPS_PROXY"),
    }
    try:
        if proxy:
            os.environ["GROK2API_PROXY"] = proxy
            os.environ["GROK2API_XAI_PROXY"] = proxy
            os.environ["HTTP_PROXY"] = proxy
            os.environ["HTTPS_PROXY"] = proxy
        # quiet=False 便于在 job 日志侧排障时对照 stdout（worker 可捕获）
        token = sso_import.sso_to_token(sso, quiet=True)
        if not token or not token.get("access_token"):
            # 再试一次（device flow 限流常见）
            time.sleep(2.0)
            token = sso_import.sso_to_token(sso, quiet=True)
        if not token or not token.get("access_token"):
            raise RuntimeError(
                "SSO 已取得但 sso_to_auth_json 转换失败（device flow 可能限流或未走代理）"
            )
        key, entry = sso_import.token_to_auth_entry(token, email=email)
        entry = dict(entry)
        entry["sso"] = sso
        entry["email"] = entry.get("email") or email
        entry["registration_password"] = entry.get("registration_password") or ""
        return {"key": key, "entry": entry, "token": token}
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def live_relogin(
    *,
    email: str,
    password: str,
    captcha_solver: Any,
    proxy: str = "",
    progress: ProgressFn | None = None,
    check_cancel: CancelFn | None = None,
) -> dict[str, Any]:
    """密码重登：过盾 + CreateSession + SSO→auth。"""

    def prog(stage: str, message: str) -> None:
        if progress:
            progress(stage, message)

    def cancel() -> None:
        if check_cancel:
            check_cancel()

    ensure_legacy_imports()
    from xconsole_client import XConsoleAuthClient
    from xconsole_client import config as C

    bridge = RmfCaptchaBridge(captcha_solver)
    email = str(email or "").strip().lower()
    password = str(password or "")
    if not email or not password:
        raise ValueError("email/password 必填")

    prog("probe", "加载页面")
    cancel()
    client = XConsoleAuthClient(debug=True, proxy=proxy or "")
    client.visit_home()
    client.load_signup_page()
    sitekey = str(
        getattr(client, "turnstile_sitekey", None) or C.TURNSTILE_SITEKEY or ""
    ).strip()
    if not sitekey:
        raise RuntimeError("无法获取 sitekey")
    signin_url = "https://accounts.x.ai/sign-in?redirect=grok-com"

    last_err = ""
    sso = None
    for i in range(1, 4):
        cancel()
        prog("captcha", f"过盾并登录（第 {i}/3 次）")
        try:
            turnstile = bridge.solve_turnstile(signin_url, sitekey)
            sso = client.obtain_session_via_password(
                email=email,
                password=password,
                turnstile_token=turnstile,
                referer=signin_url,
                retries=1,
            )
            if sso:
                break
            last_err = "CreateSession 未返回 SSO"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
    if not sso:
        raise RuntimeError(last_err or "重登失败")

    prog("export", "SSO → OAuth")
    auth_payload = _sso_to_auth(sso, email=email, proxy=proxy)
    return {
        "email": email,
        "sso": sso,
        "auth_entry": auth_payload.get("entry") or {},
        "auth_key": auth_payload.get("key") or "",
        "access_token_present": bool(
            (auth_payload.get("token") or {}).get("access_token")
        ),
        "refresh_token_present": bool(
            (auth_payload.get("token") or {}).get("refresh_token")
        ),
    }
