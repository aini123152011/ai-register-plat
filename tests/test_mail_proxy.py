"""Mail / Proxy 适配单测。"""

from __future__ import annotations

import pytest

from rmf_core.fakes import FakeMail
from rmf_mail.builder import build_mail_provider
from rmf_mail.config import MailSettings
from rmf_proxy.builder import build_proxy_pool
from rmf_proxy.config import ProxySettings
from rmf_proxy.static_pool import StaticProxyPool


@pytest.mark.asyncio
async def test_build_mail_fake_default() -> None:
    """默认 fake 邮箱。"""
    mail = build_mail_provider(MailSettings(auth_disabled=True, mode="fake"))
    assert isinstance(mail, FakeMail)
    inbox = await mail.create_inbox()
    code = await mail.wait_code(inbox)
    assert code == "123456"


@pytest.mark.asyncio
async def test_static_proxy_round_robin() -> None:
    """静态代理轮询。"""
    pool = StaticProxyPool(["http://a:1", "http://b:1"], strategy="round_robin")
    a = await pool.acquire()
    b = await pool.acquire()
    assert a.proxy_url in {"http://a:1", "http://b:1"}
    assert b.proxy_url in {"http://a:1", "http://b:1"}
    await pool.report(a, ok=False, reason="test")
    # 仍可 acquire
    c = await pool.acquire(sticky_key="job-1")
    assert c.proxy_url


@pytest.mark.asyncio
async def test_build_proxy_fake() -> None:
    """默认 fake 代理。"""
    pool = build_proxy_pool(ProxySettings(auth_disabled=True, mode="fake"))
    lease = await pool.acquire()
    assert lease.proxy_url == "" or lease.meta.get("mode") == "direct"
