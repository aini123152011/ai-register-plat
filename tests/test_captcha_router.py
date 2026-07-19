"""Captcha Router 与 HTTP 后端单测。"""

from __future__ import annotations

import pytest

from rmf_captcha.config import BackendConfig, CaptchaSettings
from rmf_captcha.builder import build_captcha_solver
from rmf_captcha.errors import CaptchaError
from rmf_captcha.router import CaptchaRouter, _Slot
from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaToken


class _OkBackend:
    """总是成功的假后端。"""

    def __init__(self, bid: str, token: str = "tok-ok") -> None:
        self.id = bid
        self.token = token
        self.calls = 0

    def supports(self, kind: str) -> bool:
        return kind == "turnstile"

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        self.calls += 1
        return CaptchaToken(token=self.token, backend_id=self.id, elapsed_ms=1)

    async def health(self) -> CaptchaHealth:
        return CaptchaHealth(backend_id=self.id, ok=True)


class _FailBackend:
    """总是失败的假后端。"""

    def __init__(self, bid: str) -> None:
        self.id = bid
        self.calls = 0

    def supports(self, kind: str) -> bool:
        return kind == "turnstile"

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        self.calls += 1
        raise CaptchaError("模拟失败", backend_id=self.id)

    async def health(self) -> CaptchaHealth:
        return CaptchaHealth(backend_id=self.id, ok=True)


@pytest.mark.asyncio
async def test_failover_uses_second_backend() -> None:
    """failover：第一后端失败后改用第二后端。"""
    a = _FailBackend("a")
    b = _OkBackend("b", token="from-b")
    router = CaptchaRouter(
        [
            _Slot(backend=a, priority=10),  # type: ignore[list-item]
            _Slot(backend=b, priority=20),  # type: ignore[list-item]
        ],
        policy="failover",
        circuit_fail_threshold=99,
    )
    token = await router.solve(
        CaptchaChallenge(kind="turnstile", website_url="https://example.test", website_key="k")
    )
    assert token.token == "from-b"
    assert token.backend_id == "b"
    assert a.calls == 1 and b.calls == 1


@pytest.mark.asyncio
async def test_all_fail_raises() -> None:
    """全部失败时抛 CaptchaError。"""
    router = CaptchaRouter(
        [
            _Slot(backend=_FailBackend("x"), priority=1),  # type: ignore[list-item]
            _Slot(backend=_FailBackend("y"), priority=2),  # type: ignore[list-item]
        ],
        policy="failover",
        circuit_fail_threshold=99,
    )
    with pytest.raises(CaptchaError):
        await router.solve(
            CaptchaChallenge(kind="turnstile", website_url="https://example.test", website_key="k")
        )


@pytest.mark.asyncio
async def test_build_fake_mode() -> None:
    """默认 fake 模式可求解。"""
    solver = build_captcha_solver(CaptchaSettings(auth_disabled=True, mode="fake"))
    token = await solver.solve(
        CaptchaChallenge(kind="turnstile", website_url="https://example.test", website_key="k")
    )
    assert token.token.startswith("fake-token-")
    h = await solver.health()
    assert h.ok is True


@pytest.mark.asyncio
async def test_settings_fleet_urls_expand() -> None:
    """fleet_urls 展开为多个 http 后端配置。"""
    s = CaptchaSettings(auth_disabled=True, 
        mode="fleet",
        fleet_urls="http://10.0.0.1:5072, http://10.0.0.2:5072",
    )
    backends = s.build_backends()
    http_ones = [b for b in backends if b.type == "yescaptcha_http"]
    assert len(http_ones) == 2
    assert http_ones[0].base_url.endswith(":5072")
