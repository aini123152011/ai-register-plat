"""根据配置装配 CaptchaSolver。"""

from __future__ import annotations

from rmf_captcha.config import BackendConfig, CaptchaSettings, Policy
from rmf_captcha.http_backend import YesCaptchaHttpBackend
from rmf_captcha.router import CaptchaRouter, _Slot
from rmf_captcha.vendor_backend import YesCaptchaVendorBackend
from rmf_core.fakes import FakeCaptcha
from rmf_core.ports.captcha import CaptchaSolver


class _FakeBackendAdapter:
    """将 FakeCaptcha 适配为 Router 后端。"""

    def __init__(self, backend_id: str = "fake") -> None:
        """初始化。"""
        self.id = backend_id
        self._inner = FakeCaptcha(backend_id=backend_id)

    def supports(self, kind: str) -> bool:
        """支持常见类型。"""
        return kind in {"turnstile", "recaptcha_v2", "hcaptcha"}

    async def solve(self, challenge):  # noqa: ANN001
        """委托 FakeCaptcha。"""
        return await self._inner.solve(challenge)

    async def health(self):  # noqa: ANN001
        """委托健康检查。"""
        return await self._inner.health()


def _backend_from_config(cfg: BackendConfig) -> object:
    """配置转后端实例。"""
    if cfg.type == "fake":
        return _FakeBackendAdapter(cfg.id)
    if cfg.type == "yescaptcha_http":
        return YesCaptchaHttpBackend(cfg)
    if cfg.type == "yescaptcha_vendor":
        return YesCaptchaVendorBackend(cfg)
    raise ValueError(f"未知后端类型: {cfg.type}")


def build_captcha_solver(
    settings: CaptchaSettings | None = None,
    *,
    backends: list[BackendConfig] | None = None,
    policy: Policy | None = None,
) -> CaptchaSolver:
    """构建 CaptchaSolver（通常为 CaptchaRouter）。

    参数:
        settings: 环境快捷配置；与 backends 二选一优先 backends。
        backends: 显式后端列表。
        policy: 覆盖调度策略。
    """
    settings = settings or CaptchaSettings()
    cfgs = backends if backends is not None else settings.build_backends()
    if not cfgs:
        cfgs = [BackendConfig(id="fake", type="fake")]

    slots: list[_Slot] = []
    for cfg in cfgs:
        if not cfg.enabled:
            continue
        backend = _backend_from_config(cfg)
        slots.append(
            _Slot(
                backend=backend,  # type: ignore[arg-type]
                weight=cfg.weight,
                priority=cfg.priority,
            )
        )
    if not slots:
        slots = [_Slot(backend=_FakeBackendAdapter(), weight=1, priority=1)]  # type: ignore[list-item]

    return CaptchaRouter(
        slots,
        policy=policy or settings.resolved_policy(),
        global_max_inflight=settings.global_max_inflight,
        circuit_fail_threshold=settings.circuit_fail_threshold,
        circuit_open_sec=settings.circuit_open_sec,
    )
