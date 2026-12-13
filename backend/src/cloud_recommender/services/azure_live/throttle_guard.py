"""Provider-aware throttling protection for Azure Cost Management queries (U6.3).

Independent CLI verification (2026-12-04) received HTTP 429 from the Cost Management Query API twice.
A throttled request must never become an empty successful response or a zero expenditure, and must not
trigger a retry storm. This guard provides, per (connection, subscription, query) key:

* de-duplication of identical in-flight requests (one network call, many awaiting callers);
* a cooldown after HTTP 429 that honours Retry-After, with exponential backoff and jitter for repeated 429s;
* a bounded last-success cache so valid financial evidence is preserved and shown with its timestamp;
* a circuit state that the caller reports as an explicit "throttled" availability state.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

MIN_COOLDOWN_SECONDS = 30.0
MAX_COOLDOWN_SECONDS = 900.0  # 15 minutes
SUCCESS_TTL_SECONDS = 15 * 60.0


@dataclass
class _Entry:
    consecutive_429: int = 0
    cooldown_until: float = 0.0
    last_success_at: float | None = None
    last_success_value: Any = None
    inflight: asyncio.Future[Any] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ThrottleStatus:
    throttled: bool
    retry_after_seconds: float
    last_success_age_seconds: float | None
    consecutive_429: int


class CostQueryThrottleGuard:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = lambda: random.uniform(0.0, 1.0),
    ) -> None:
        self._clock = clock
        self._jitter = jitter
        self._entries: dict[str, _Entry] = {}

    def _entry(self, key: str) -> _Entry:
        return self._entries.setdefault(key, _Entry())

    def status(self, key: str) -> ThrottleStatus:
        e = self._entry(key)
        now = self._clock()
        remaining = max(0.0, e.cooldown_until - now)
        age = None if e.last_success_at is None else now - e.last_success_at
        return ThrottleStatus(remaining > 0, remaining, age, e.consecutive_429)

    def cached(self, key: str) -> Any | None:
        e = self._entry(key)
        if e.last_success_at is None:
            return None
        value: Any = e.last_success_value
        return value if self._clock() - e.last_success_at <= SUCCESS_TTL_SECONDS else None

    def last_success(self, key: str) -> tuple[Any, float] | None:
        """The last valid value regardless of TTL, with its age. Used to PRESERVE evidence while throttled."""
        e = self._entry(key)
        if e.last_success_at is None:
            return None
        return e.last_success_value, self._clock() - e.last_success_at

    def record_success(self, key: str, value: Any) -> None:
        e = self._entry(key)
        e.consecutive_429 = 0
        e.cooldown_until = 0.0
        e.last_success_at = self._clock()
        e.last_success_value = value

    def record_throttled(self, key: str, retry_after: float | None) -> float:
        """Start (or extend) a cooldown and return its length in seconds. No immediate retry is ever made."""
        e = self._entry(key)
        e.consecutive_429 += 1
        backoff = MIN_COOLDOWN_SECONDS * (2 ** (e.consecutive_429 - 1))
        base = max(float(retry_after) if retry_after else 0.0, backoff)
        cooldown = float(min(MAX_COOLDOWN_SECONDS, base + self._jitter() * 0.25 * base))
        e.cooldown_until = self._clock() + cooldown
        return cooldown

    async def run(self, key: str, call: Callable[[], Awaitable[Any]]) -> tuple[str, Any]:
        """Execute `call` at most once for concurrent callers.

        Returns ("cooldown", ThrottleStatus) without any network call while cooling down, ("shared", value)
        for a caller that joined an in-flight request, and ("ok", value) for the caller that made the call.
        Only the "ok" caller reports success/throttle back to the guard (no double counting).
        """
        e = self._entry(key)
        st = self.status(key)
        if st.throttled:
            return "cooldown", st
        if e.inflight is not None and not e.inflight.done():
            return "shared", await asyncio.shield(e.inflight)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        e.inflight = fut
        try:
            value = await call()
            fut.set_result(value)
            return "ok", value
        except BaseException as exc:  # propagate to every waiter
            if not fut.done():
                fut.set_exception(exc)
                fut.exception()  # mark retrieved so an unawaited future does not warn
            raise
        finally:
            e.inflight = None


_GUARD = CostQueryThrottleGuard()


def get_cost_throttle_guard() -> CostQueryThrottleGuard:
    return _GUARD
