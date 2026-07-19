"""多后端 Captcha 路由器：健康、熔断、加权与故障转移。"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from rmf_captcha.config import Policy
from rmf_captcha.errors import CaptchaError
from rmf_core.ports.captcha import CaptchaChallenge, CaptchaHealth, CaptchaToken


class CaptchaBackend(Protocol):
    """Router 内部后端协议。"""

    id: str

    def supports(self, kind: str) -> bool:
        """是否支持挑战类型。"""
        ...

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """求解。"""
        ...

    async def health(self) -> CaptchaHealth:
        """健康检查。"""
        ...


@dataclass
class _Circuit:
    """简单熔断状态。"""

    failures: int = 0
    opened_until: float = 0.0

    def allow(self) -> bool:
        """当前是否允许尝试。"""
        return time.monotonic() >= self.opened_until

    def on_success(self) -> None:
        """成功则复位。"""
        self.failures = 0
        self.opened_until = 0.0

    def on_failure(self, threshold: int, open_sec: float) -> None:
        """失败累计，达阈值则打开熔断。"""
        self.failures += 1
        if self.failures >= threshold:
            self.opened_until = time.monotonic() + open_sec
            self.failures = 0


@dataclass
class _Slot:
    """后端槽位：实现 + 权重/优先级 + 熔断。"""

    backend: CaptchaBackend
    weight: int = 1
    priority: int = 100
    circuit: _Circuit = field(default_factory=_Circuit)


class CaptchaRouter:
    """统一 CaptchaSolver：在多个后端间调度。"""

    def __init__(
        self,
        slots: list[_Slot],
        *,
        policy: Policy = "failover",
        global_max_inflight: int = 32,
        circuit_fail_threshold: int = 3,
        circuit_open_sec: float = 30.0,
        router_id: str = "captcha-router",
    ) -> None:
        """初始化路由器。

        参数:
            slots: 后端槽位列表。
            policy: priority | weighted | failover。
            global_max_inflight: 全局并发上限。
            circuit_fail_threshold: 连续失败熔断阈值。
            circuit_open_sec: 熔断打开时长。
            router_id: 路由器自身 id。
        """
        if not slots:
            raise ValueError("CaptchaRouter 至少需要一个后端")
        self.id = router_id
        self.slots = slots
        self.policy = policy
        self._global_sem = asyncio.Semaphore(global_max_inflight)
        self._circuit_fail_threshold = circuit_fail_threshold
        self._circuit_open_sec = circuit_open_sec

    async def health(self) -> CaptchaHealth:
        """聚合健康：任一后端 ok 则整体 ok。"""
        reports: list[CaptchaHealth] = []
        for slot in self.slots:
            try:
                reports.append(await slot.backend.health())
            except Exception as e:  # noqa: BLE001
                reports.append(
                    CaptchaHealth(backend_id=slot.backend.id, ok=False, message=str(e))
                )
        ok_any = any(r.ok and slot.circuit.allow() for r, slot in zip(reports, self.slots))
        msg = "; ".join(f"{r.backend_id}={'ok' if r.ok else r.message}" for r in reports)
        return CaptchaHealth(
            backend_id=self.id,
            ok=ok_any,
            inflight=0,
            message=msg,
        )

    async def backends_status(self) -> list[dict[str, Any]]:
        """返回各后端状态（供 Admin API）。"""
        out: list[dict[str, Any]] = []
        for slot in self.slots:
            h = await slot.backend.health()
            out.append(
                {
                    "id": slot.backend.id,
                    "ok": h.ok,
                    "circuit_open": not slot.circuit.allow(),
                    "weight": slot.weight,
                    "priority": slot.priority,
                    "message": h.message,
                    "latency_ms": h.latency_ms,
                    "inflight": h.inflight,
                }
            )
        return out

    def _candidates(self, kind: str) -> list[_Slot]:
        """筛选支持类型且熔断未打开的槽位。"""
        return [
            s
            for s in self.slots
            if s.backend.supports(kind) and s.circuit.allow()
        ]

    def _order_for_attempt(self, slots: list[_Slot]) -> list[_Slot]:
        """按策略排序/抽样本次尝试顺序。"""
        if not slots:
            return []
        if self.policy == "priority":
            return sorted(slots, key=lambda s: (s.priority, s.backend.id))
        if self.policy == "weighted":
            # 加权随机打乱：多次抽样不放回近似
            remaining = list(slots)
            ordered: list[_Slot] = []
            while remaining:
                total = sum(max(1, s.weight) for s in remaining)
                r = random.uniform(0, total)
                acc = 0.0
                chosen = remaining[0]
                for s in remaining:
                    acc += max(1, s.weight)
                    if r <= acc:
                        chosen = s
                        break
                ordered.append(chosen)
                remaining.remove(chosen)
            return ordered
        # failover: 按 priority 升序，全部作为候选链
        return sorted(slots, key=lambda s: (s.priority, s.backend.id))

    async def solve(self, challenge: CaptchaChallenge) -> CaptchaToken:
        """求解；失败时按策略尝试其它后端（重新 solve，不复用 token）。"""
        async with self._global_sem:
            candidates = self._candidates(challenge.kind)
            if not candidates:
                # 熔断全开时仍尝试全部支持类型的后端一次
                candidates = [s for s in self.slots if s.backend.supports(challenge.kind)]
            if not candidates:
                raise CaptchaError(f"无可用后端支持 {challenge.kind}", retryable=False)

            ordered = self._order_for_attempt(candidates)
            errors: list[str] = []

            if self.policy in {"priority", "weighted"}:
                # 只打第一个选中的；失败再试剩余（与 failover 类似但首跳不同）
                chain = ordered
            else:
                chain = ordered

            for slot in chain:
                try:
                    token = await slot.backend.solve(challenge)
                    slot.circuit.on_success()
                    return token
                except CaptchaError as e:
                    slot.circuit.on_failure(
                        self._circuit_fail_threshold,
                        self._circuit_open_sec,
                    )
                    errors.append(f"{slot.backend.id}: {e}")
                    continue
                except Exception as e:  # noqa: BLE001
                    slot.circuit.on_failure(
                        self._circuit_fail_threshold,
                        self._circuit_open_sec,
                    )
                    errors.append(f"{slot.backend.id}: {e}")
                    continue

            raise CaptchaError(
                "全部后端求解失败: " + " | ".join(errors[:6]),
                retryable=True,
            )
