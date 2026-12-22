"""Per-user rate limit and global caps toward the CMS and the student portal.

Each user may send at most 30 CMS requests in any 60 seconds, and at most 10
at once (docs/engineering/operations.md#rate-limits). Two rules enforce this
together:

- a token bucket of 10 tokens that refills at 30 per minute, which sets the
  burst;
- a sliding 60-second window of 30 requests, because the bucket alone would
  allow 10 + 30 = 40 requests in the first minute.

A request over the limit is not sent: `acquire` raises `RateLimitedError` and
uses up nothing. One `SessionPool.get` counts as one request, including the
NTLM handshake legs and redirect hops it needs. Student portal requests
(`SessionPool.portal_get`, T088) share the same allowance but count one
request per hop, the session bootstrap included, because the portal redirects
through several pages; NTLM handshake legs still don't count.

On top of that, a global cap limits what the whole server sends to one upstream
host, across all users (T059): 5 requests per second by default, one cap for the
CMS and one for the portal. Requests are counted the same way as for the per-user
limit, and only after the per-user limit let them through. `GlobalRateLimiter`
enforces it within one process; `SharedRateBudget` (`cms/rate_budget.py`, T116)
enforces it across `web` and the notifier through Postgres, with the same rules
(`next_slot`, `take_slot`).
"""

import asyncio
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

logger = logging.getLogger(__name__)

REQUESTS_PER_MINUTE = 30
BURST = 10
WINDOW_SECONDS = 60.0

GLOBAL_REQUESTS_PER_SECOND = 5.0
GLOBAL_MAX_WAIT_SECONDS = 2.0
GLOBAL_WINDOW_SECONDS = 1.0


class RateLimitedError(Exception):
    """The user hit the per-user CMS rate limit; the request was not sent."""

    code = "rate_limited"

    def __init__(self) -> None:
        super().__init__("Too many CMS requests in a short time. Try again shortly.")


@dataclass
class _UserState:
    tokens: float
    updated: float
    sent: deque[float] = field(default_factory=deque)


class RateLimiter:
    """Allows each user `per_minute` CMS requests per minute, `burst` at once."""

    def __init__(
        self,
        *,
        per_minute: int = REQUESTS_PER_MINUTE,
        burst: int = BURST,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._per_minute = per_minute
        self._burst = burst
        self._refill_per_second = per_minute / WINDOW_SECONDS
        self._clock = clock
        self._lock = threading.Lock()
        self._users: dict[str, _UserState] = {}

    def acquire(self, user_id: str) -> None:
        """Take one request from `user_id`'s allowance.

        Raises `RateLimitedError`, without using anything up, when the user
        is over the limit.
        """
        with self._lock:
            now = self._clock()
            state = self._users.get(user_id)
            if state is None:
                state = _UserState(tokens=float(self._burst), updated=now)
                self._users[user_id] = state
            else:
                elapsed = now - state.updated
                state.tokens = min(
                    float(self._burst),
                    state.tokens + elapsed * self._refill_per_second,
                )
                state.updated = now
            while state.sent and state.sent[0] <= now - WINDOW_SECONDS:
                state.sent.popleft()
            if state.tokens < 1 or len(state.sent) >= self._per_minute:
                raise RateLimitedError()
            state.tokens -= 1
            state.sent.append(now)

    def available(self, user_id: str) -> int:
        """How many requests `user_id` could send now, without using any up."""
        with self._lock:
            state = self._users.get(user_id)
            if state is None:
                return min(self._burst, self._per_minute)
            now = self._clock()
            tokens = min(
                float(self._burst),
                state.tokens + (now - state.updated) * self._refill_per_second,
            )
            recent = sum(1 for sent in state.sent if sent > now - WINDOW_SECONDS)
            return max(0, min(int(tokens), self._per_minute - recent))

    def __repr__(self) -> str:
        return (
            f"RateLimiter(per_minute={self._per_minute}, burst={self._burst}, "
            f"users={len(self._users)})"
        )


class GlobalLimiter(Protocol):
    """What `SessionPool` needs from a global cap: one live slot per request hop.

    `GlobalRateLimiter` (in-process) and `SharedRateBudget` (Postgres, T116) both
    provide it.
    """

    def acquire(self) -> None: ...

    async def aacquire(self) -> None: ...


@dataclass(frozen=True)
class SlotState:
    """A global cap's state: a token bucket and the latest send times (T059).

    The bucket refills at `per_second` with a burst of `slot_burst(per_second)`;
    `sends` holds the scheduled send times of the latest `burst` requests, oldest
    first, some maybe still ahead, because the bucket alone would let a full burst
    and the refill through in the same second. `tokens` None means a full bucket.
    The same rules run in process (`GlobalRateLimiter`) and on a Postgres row
    (`SharedRateBudget`).
    """

    tokens: float | None = None
    updated: float | None = None
    sends: tuple[float, ...] = ()


def slot_burst(per_second: float) -> int:
    """The bucket size for `per_second`: one second's worth, at least 1."""
    return max(1, math.floor(per_second))


def _tokens_at(state: SlotState, at: float, per_second: float, burst: int) -> float:
    if state.tokens is None or state.updated is None:
        return float(burst)
    return min(float(burst), state.tokens + max(0.0, at - state.updated) * per_second)


def next_slot(state: SlotState, now: float, per_second: float) -> float:
    """The earliest time at or after `now` a request may be sent.

    Never earlier than the last slot taken, so slots go out in the order they
    were taken.
    """
    burst = slot_burst(per_second)
    start = now if state.updated is None else max(now, state.updated)
    tokens = _tokens_at(state, start, per_second, burst)
    ready = start if tokens >= 1 else start + (1 - tokens) / per_second
    if len(state.sends) >= burst:
        ready = max(ready, state.sends[-burst] + GLOBAL_WINDOW_SECONDS)
    return ready


def take_slot(state: SlotState, at: float, per_second: float) -> SlotState:
    """`state` after taking the slot at `at`, a time `next_slot` allowed."""
    burst = slot_burst(per_second)
    return SlotState(
        tokens=_tokens_at(state, at, per_second, burst) - 1,
        updated=at,
        sends=(*state.sends, at)[-burst:],
    )


class GlobalRateLimiter:
    """Caps the requests one process sends to one upstream host (T059).

    At most `per_second` requests leave in any one second across all users: a
    token bucket that refills at `per_second`, with a burst of one second's
    worth, together with a sliding one-second window of as many requests
    (`SlotState`). A fractional rate keeps a burst of 1.

    A request with no free slot waits for the next one, in arrival order; one
    that would have to wait more than `max_wait` seconds (2 s by default) gets
    `RateLimitedError` at once, without being sent and without using a slot.
    A slot is taken when the wait starts, so an abandoned wait only makes the
    cap stricter. One limiter is global only within one process: `web` uses it
    alone in tests and local runs, and as the fallback of the shared Postgres
    budget (`SharedRateBudget`, T116) while the database can't be reached.
    """

    def __init__(
        self,
        *,
        per_second: float = GLOBAL_REQUESTS_PER_SECOND,
        max_wait: float = GLOBAL_MAX_WAIT_SECONDS,
        upstream: str = "cms",
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not per_second > 0 or math.isinf(per_second):
            raise ValueError("per_second must be a positive number")
        self._per_second = per_second
        self._max_wait = max_wait
        self._upstream = upstream
        self._clock = clock
        self._sleep = sleep
        self._async_sleep = async_sleep
        self._lock = threading.Lock()
        self._state = SlotState()
        self._refused = 0

    @property
    def per_second(self) -> float:
        """The cap, in requests per second."""
        return self._per_second

    def reserve(self) -> float:
        """Take the next free slot and return how many seconds to wait for it.

        Raises `RateLimitedError`, taking nothing, when that is more than
        `max_wait` seconds away.
        """
        with self._lock:
            now = self._clock()
            ready = next_slot(self._state, now, self._per_second)
            wait = ready - now
            if wait > self._max_wait:
                self._refused += 1
                # No user or path: the cap is the server's, not a student's.
                logger.warning(
                    "global_rate_limited",
                    extra={"upstream": self._upstream, "refused_total": self._refused},
                )
                raise RateLimitedError()
            self._state = take_slot(self._state, ready, self._per_second)
            return max(0.0, wait)

    def acquire(self) -> None:
        """Wait in this thread for a slot (`reserve`); for code off the event loop."""
        wait = self.reserve()
        if wait > 0:
            self._sleep(wait)

    async def aacquire(self) -> None:
        """Wait on the event loop for a slot (`reserve`)."""
        wait = self.reserve()
        if wait > 0:
            await self._async_sleep(wait)

    def __repr__(self) -> str:
        return (
            f"GlobalRateLimiter(upstream={self._upstream!r}, "
            f"per_second={self._per_second})"
        )
