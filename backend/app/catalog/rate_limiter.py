"""Adaptive async token-bucket rate limiters and monthly quota trackers for upstream APIs."""

from __future__ import annotations

import asyncio
import contextvars
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
import heapq
import time
from typing import Any, AsyncIterator, Iterator

_BACKGROUND_CTX: contextvars.ContextVar[bool] = contextvars.ContextVar("homehub_bg_sync", default=False)


def is_background_task() -> bool:
    """Return True when executing inside one of the periodic background sync loops."""
    return _BACKGROUND_CTX.get()


@contextmanager
def background_sync_context() -> Iterator[None]:
    """Mark async work inside this context as background priority so UI requests go first."""
    token = _BACKGROUND_CTX.set(True)
    try:
        yield
    finally:
        _BACKGROUND_CTX.reset(token)


class AsyncRateLimiter:
    """Priority-aware async token-bucket + concurrency gate with 429 AIMD backoff."""

    def __init__(
        self,
        name: str,
        *,
        max_rps: float,
        min_rps: float,
        concurrency: int = 4,
    ) -> None:
        self.name = name
        self.max_rps = max(0.05, float(max_rps))
        self.min_rps = max(0.05, min(float(min_rps), self.max_rps))
        self.current_rps = self.max_rps
        self.concurrency = max(1, int(concurrency))

        self._in_flight: int = 0
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._seq: int = 0
        self._next_slot_mono: float = 0.0
        self._blocked_until_mono: float = 0.0
        self._blocked_until_iso: str = ""
        self._clean_streak: int = 0
        self.requests_total: int = 0
        self.rate_limits_hit: int = 0

    def _clear_expired_block(self, now: float) -> None:
        if self._blocked_until_mono > 0.0 and now >= self._blocked_until_mono:
            self._blocked_until_mono = 0.0
            self._blocked_until_iso = ""

    def _has_waiting_interactive(self) -> bool:
        return any(prio == 0 and not fut.done() for prio, _, fut in self._waiters)

    def _wake_waiters(self) -> None:
        while self._waiters and self._in_flight < self.concurrency:
            _, _, fut = heapq.heappop(self._waiters)
            if fut.done():
                continue
            self._in_flight += 1
            fut.set_result(None)

    @property
    def is_blocked(self) -> bool:
        self._clear_expired_block(time.monotonic())
        return self._blocked_until_mono > 0.0

    @property
    def blocked_until_iso(self) -> str:
        if not self.is_blocked:
            return ""
        return self._blocked_until_iso

    def seconds_until_unblocked(self) -> float:
        now = time.monotonic()
        self._clear_expired_block(now)
        if self._blocked_until_mono <= 0.0:
            return 0.0
        return max(0.0, self._blocked_until_mono - now)

    @asynccontextmanager
    async def acquire(
        self,
        *,
        background: bool | None = None,
        max_wait_sec: float | None = None,
    ) -> AsyncIterator[None]:
        """Acquire a concurrency slot (interactive priority ahead of background) and one rate token."""
        is_bg = is_background_task() if background is None else background
        priority = 1 if is_bg else 0

        # 1. Wait out any active 429 cooldown BEFORE holding a concurrency slot
        while True:
            now = time.monotonic()
            self._clear_expired_block(now)
            if self._blocked_until_mono <= 0.0:
                break
            rem = self._blocked_until_mono - now
            if max_wait_sec is not None and rem > max_wait_sec:
                raise TimeoutError(f"{self.name} cooldown ({rem:.1f}s) exceeds max wait ({max_wait_sec:.1f}s)")
            await asyncio.sleep(rem)

        # 2. Acquire concurrency slot with priority transfer invariant
        acquired = False
        fut: asyncio.Future[None] | None = None
        try:
            if self._in_flight < self.concurrency and not (is_bg and self._has_waiting_interactive()):
                self._in_flight += 1
                acquired = True
            else:
                self._seq += 1
                fut = asyncio.get_running_loop().create_future()
                heapq.heappush(self._waiters, (priority, self._seq, fut))
                if max_wait_sec is not None:
                    await asyncio.wait_for(fut, timeout=max_wait_sec)
                else:
                    await fut
                acquired = True

            # 3. Wait any late-arriving block, then reserve and sleep ONE token interval
            now = time.monotonic()
            self._clear_expired_block(now)
            if self._blocked_until_mono > now:
                rem = self._blocked_until_mono - now
                if max_wait_sec is not None and rem > max_wait_sec:
                    raise TimeoutError(f"{self.name} cooldown ({rem:.1f}s) exceeds max wait ({max_wait_sec:.1f}s)")
                await asyncio.sleep(rem)
                now = time.monotonic()
                self._clear_expired_block(now)

            interval = 1.0 / max(self.min_rps, self.current_rps)
            base = max(now, self._blocked_until_mono)
            planned_wait = max(0.0, max(base, self._next_slot_mono) - now)
            if max_wait_sec is not None and planned_wait > max_wait_sec:
                raise TimeoutError(f"{self.name} wait ({planned_wait:.1f}s) exceeds max wait ({max_wait_sec:.1f}s)")

            if base >= self._next_slot_mono:
                self._next_slot_mono = base + interval
            else:
                self._next_slot_mono += interval
            self.requests_total += 1

            if planned_wait > 0.0:
                await asyncio.sleep(planned_wait)

            yield
        finally:
            if fut is not None:
                if not fut.done():
                    fut.cancel()
                elif not fut.cancelled():
                    acquired = True
            if acquired:
                self._in_flight = max(0, self._in_flight - 1)
                self._wake_waiters()

    def record_success(self) -> None:
        """Gradually recover RPS toward max_rps after sustained clean responses (AIMD)."""
        self._clean_streak += 1
        if self.current_rps < self.max_rps and self._clean_streak >= 25:
            self._clean_streak = 0
            self.current_rps = min(self.max_rps, round(self.current_rps * 1.1 + 0.05, 3))

    def record_rate_limit(self, retry_after_sec: float = 30.0) -> str:
        """Apply immediate Retry-After pause and halve current_rps to settle under the upstream limit."""
        pause = max(1.0, float(retry_after_sec))
        self.rate_limits_hit += 1
        self._clean_streak = 0
        self.current_rps = max(self.min_rps, round(self.current_rps * 0.5, 3))
        now_mono = time.monotonic()
        self._blocked_until_mono = max(self._blocked_until_mono, now_mono + pause)
        self._next_slot_mono = max(self._next_slot_mono, self._blocked_until_mono)
        until_dt = datetime.now(timezone.utc) + timedelta(seconds=pause)
        self._blocked_until_iso = until_dt.isoformat()
        return self._blocked_until_iso

    def stats(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "current_rps": round(self.current_rps, 2),
            "max_rps": round(self.max_rps, 2),
            "concurrency": self.concurrency,
            "blocked_until": self.blocked_until_iso,
            "requests_total": self.requests_total,
            "rate_limits_hit": self.rate_limits_hit,
        }


class MonthlyQuotaTracker:
    """Tracks Watchmode monthly credit headers (X-Account-Quota / X-Account-Quota-Used / X-RateLimit-Remaining)."""

    def __init__(self, *, reserve_credits: int = 40) -> None:
        self.reserve_credits = max(0, int(reserve_credits))
        self.quota_limit: int | None = None
        self.quota_used: int | None = None
        self.quota_remaining: int | None = None
        self.updated_at: str = ""

    def load_snapshot(self, snap: dict[str, Any] | None) -> None:
        if not isinstance(snap, dict):
            return
        if isinstance(snap.get("quota_limit"), int):
            self.quota_limit = snap["quota_limit"]
        if isinstance(snap.get("quota_used"), int):
            self.quota_used = snap["quota_used"]
        if isinstance(snap.get("quota_remaining"), int):
            self.quota_remaining = snap["quota_remaining"]
        if isinstance(snap.get("updated_at"), str):
            self.updated_at = snap["updated_at"]

    def update_from_headers(self, headers: Any) -> bool:
        """Parse Watchmode quota headers case-insensitively. Returns True when quota data was observed."""
        if not headers:
            return False

        def _parse_int(name: str) -> int | None:
            raw = headers.get(name)
            if raw is None:
                return None
            try:
                return int(str(raw).strip())
            except ValueError:
                return None

        limit = _parse_int("x-account-quota") or _parse_int("x-ratelimit-limit")
        used = _parse_int("x-account-quota-used")
        remaining = _parse_int("x-ratelimit-remaining")

        observed = False
        if limit is not None and limit > 0:
            self.quota_limit = limit
            observed = True
        if used is not None and used >= 0:
            self.quota_used = used
            observed = True
        if remaining is not None and remaining >= 0:
            self.quota_remaining = remaining
            observed = True

        if self.quota_limit is not None and self.quota_used is not None and remaining is None:
            self.quota_remaining = max(0, self.quota_limit - self.quota_used)
        elif self.quota_limit is not None and self.quota_remaining is not None and used is None:
            self.quota_used = max(0, self.quota_limit - self.quota_remaining)

        if observed:
            self.updated_at = datetime.now(timezone.utc).isoformat()
        return observed

    def can_spend_background(self, credits_needed: int = 2) -> bool:
        """Allow background batch spending as long as remaining credits stay above interactive reserve."""
        if self.quota_remaining is None:
            return True
        return (self.quota_remaining - credits_needed) >= self.reserve_credits

    def stats(self) -> dict[str, Any]:
        return {
            "quota_limit": self.quota_limit,
            "quota_used": self.quota_used,
            "quota_remaining": self.quota_remaining,
            "reserve_credits": self.reserve_credits,
            "background_allowed": self.can_spend_background(2),
            "updated_at": self.updated_at,
        }
