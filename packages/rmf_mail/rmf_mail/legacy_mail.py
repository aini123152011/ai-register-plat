"""基于上级 moemail.create_mailbox / fetch_messages 的 MailProvider。"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from rmf_core.ports.mail import Inbox
from rmf_mail.config import MailSettings
from rmf_mail.legacy_path import ensure_moemail_importable


class LegacyMailProvider:
    """调用 Cracker/moemail.py 的多厂商临时邮箱。"""

    def __init__(self, settings: MailSettings | None = None) -> None:
        """初始化。

        参数:
            settings: 邮箱配置；默认从环境加载。
        """
        self.settings = settings or MailSettings()
        ensure_moemail_importable()

    def _kwargs(self) -> dict[str, Any]:
        """构造 create/fetch 公共参数。"""
        s = self.settings
        kw: dict[str, Any] = {
            "provider": s.provider or "moemail",
        }
        if s.api_key:
            kw["api_key"] = s.api_key
        if s.base_url:
            kw["base_url"] = s.base_url
        if s.domain:
            kw["domain"] = s.domain
        return kw

    async def create_inbox(self, **kwargs: Any) -> Inbox:
        """创建临时邮箱。"""
        ensure_moemail_importable()
        import moemail

        call_kw = self._kwargs()
        call_kw.update({k: v for k, v in kwargs.items() if v is not None})

        def _create() -> dict[str, Any]:
            # YYDS 公共域名常被限制：未指定 domain 时自动 pick 可用域名
            prov = str(call_kw.get("provider") or "moemail").lower()
            if prov in {"yyds", "yydsmail"} and not call_kw.get("domain"):
                try:
                    picked = moemail.yyds_pick_domain(
                        api_key=call_kw.get("api_key"),
                        base_url=call_kw.get("base_url"),
                    )
                    if picked:
                        call_kw["domain"] = picked
                except Exception:
                    pass
            try:
                return moemail.create_mailbox(**call_kw)
            except Exception as first_err:
                # shared_domain_restricted：再 pick 一次并重试
                msg = str(first_err).lower()
                if "shared_domain_restricted" in msg or "restricted" in msg:
                    try:
                        picked = moemail.yyds_pick_domain(
                            api_key=call_kw.get("api_key"),
                            base_url=call_kw.get("base_url"),
                        )
                        if picked:
                            call_kw["domain"] = picked
                            return moemail.create_mailbox(**call_kw)
                    except Exception:
                        pass
                raise

        data = await asyncio.to_thread(_create)
        email_id = str(data.get("id") or data.get("emailId") or "")
        address = str(data.get("email") or data.get("address") or "")
        if not email_id or not address:
            raise RuntimeError(f"创建邮箱返回异常: {data}")
        return Inbox(
            address=address,
            inbox_id=email_id,
            meta={
                "provider": call_kw.get("provider"),
                "token": data.get("token") or "",
                "raw_keys": list(data.keys()),
            },
        )

    async def wait_code(
        self,
        inbox: Inbox,
        *,
        pattern: str = r"\d{4,8}",
        timeout: float = 120.0,
    ) -> str:
        """轮询收件箱直到匹配验证码。

        优先使用 moemail 提取的 ``extracted.codes``，否则对正文跑正则。
        xAI 验证码通常为 6 位字母数字，默认 pattern 偏数字；
        可通过 pattern 传入 ``[A-Z0-9]{6}``。
        """
        ensure_moemail_importable()
        import moemail

        rx = re.compile(pattern, re.I)
        # xAI 验证码通常是 6 位字母数字（含大写）
        rx_xai = re.compile(r"\b([A-Z0-9]{6})\b")
        rx_digit = re.compile(r"\b(\d{6})\b")
        deadline = time.monotonic() + float(timeout)
        poll = max(0.5, float(self.settings.poll_interval_sec))
        kw = self._kwargs()

        def _fetch() -> list[dict[str, Any]]:
            return moemail.fetch_messages(
                inbox.inbox_id,
                provider=kw.get("provider"),
                api_key=kw.get("api_key"),
                base_url=kw.get("base_url"),
                include_details=True,
                address=inbox.address,
                token=str(inbox.meta.get("token") or "") or None,
            )

        def _score_code(c: str) -> int:
            """分越高越像 xAI 验证码。"""
            c2 = str(c).strip().upper().replace(" ", "").replace("-", "")
            if len(c2) != 6:
                return 0
            # 排除常见噪声
            if c2 in {"XAI0X1", "ABCDEF", "000000", "123456"}:
                return 1
            has_letter = any(ch.isalpha() for ch in c2)
            has_digit = any(ch.isdigit() for ch in c2)
            if has_letter and has_digit:
                return 100
            if has_digit and not has_letter:
                return 80
            if has_letter and not has_digit:
                return 60
            return 10

        def _pick_code(candidates: list[str]) -> str | None:
            best = ""
            best_score = 0
            for c in candidates:
                c2 = str(c).strip().upper().replace(" ", "").replace("-", "")
                sc = _score_code(c2)
                # 也接受调用方 pattern 匹配到的长度 4-8 数字
                if sc == 0 and rx.fullmatch(c2) and 4 <= len(c2) <= 8:
                    sc = 40 if len(c2) == 6 else 20
                if sc > best_score:
                    best_score = sc
                    best = c2
            return best if best_score >= 40 else None

        last_err = ""
        while time.monotonic() < deadline:
            try:
                messages = await asyncio.to_thread(_fetch)
            except Exception as e:  # noqa: BLE001
                last_err = str(e)
                await asyncio.sleep(poll)
                continue

            for msg in messages or []:
                if not isinstance(msg, dict):
                    continue
                # 优先主题 + 正文；忽略超长 html 噪声中的随机 6 位串靠评分过滤
                subject = str(msg.get("subject") or "")
                content = "\n".join(
                    str(msg.get(k) or "")
                    for k in ("content", "text", "body", "html")
                )
                blob = subject + "\n" + content
                # 发件人过滤：优先 x.ai 相关邮件
                from_addr = str(
                    msg.get("from_address") or msg.get("from") or msg.get("sender") or ""
                ).lower()
                if from_addr and ("x.ai" not in from_addr and "xai" not in from_addr):
                    # 仍尝试，但降低优先级：先扫所有再挑
                    pass

                candidates: list[str] = []
                extracted = msg.get("extracted")
                if isinstance(extracted, dict):
                    raw_codes = extracted.get("codes") or []
                    if isinstance(raw_codes, list):
                        candidates.extend(str(c) for c in raw_codes if c)

                # 主题里的码优先加入（插到前面）
                subject_codes = rx_xai.findall(subject.upper()) + rx_digit.findall(subject)
                candidates = subject_codes + candidates
                candidates.extend(rx_xai.findall(blob.upper()))
                candidates.extend(rx_digit.findall(blob))
                candidates.extend(rx.findall(blob))

                picked = _pick_code(candidates)
                if picked:
                    return picked

            await asyncio.sleep(poll)

        raise TimeoutError(
            f"等待邮箱验证码超时（{timeout}s）address={inbox.address} last_err={last_err}"
        )

    async def close(self, inbox: Inbox) -> None:
        """MoeMail 等通常无需显式关闭。"""
        _ = inbox
