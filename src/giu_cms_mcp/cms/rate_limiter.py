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

On top of that, `GlobalRateLimiter` caps what the whole server sends to one
upstream host, across all users (T059): 5 requests per second by default, one
limiter for the CMS and one for the portal. Requests are counted the same way
as for the per-user limit, and only after the per-user limit let them through.
"""

import asyncio
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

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


class GlobalRateLimiter:
    """Caps the requests the whole server sends to one upstream host (T059).

    At most `per_second` requests leave in any one second across all users: a
    token bucket that refills at `per_second`, with a burst of one second's
    worth, together with a sliding one-second window of as many requests,
    because the bucket alone would let a full burst and the refill through in
    the same second. A fractional rate keeps a burst of 1.

    A request with no free slot waits for the next one, in arrival order; one
    that would have to wait more than `max_wait` seconds (2 s by default) gets
    `RateLimitedError` at once, without being sent and without using a slot.
    A slot is taken when the wait starts, so an abandoned wait only makes the
    cap stricter. One limiter is global only within one process: `web` runs a
    single replica (D15).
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
        self._burst = max(1, math.floor(per_second))
        self._max_wait = max_wait
        self._upstream = upstream
        self._clock = clock
        self._sleep = sleep
        self._async_sleep = async_sleep
        self._lock = threading.Lock()
        self._tokens = float(self._burst)
        self._updated: float | None = None
        # The send times of the latest `burst` requests, some maybe still ahead.
        self._scheduled: deque[float] = deque(maxlen=self._burst)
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
            if self._updated is None:
                start, tokens = now, self._tokens
            else:
                start = max(now, self._updated)
                tokens = min(
                    float(self._burst),
                    self._tokens + (start - self._updated) * self._per_second,
                )
            ready = start if tokens >= 1 else start + (1 - tokens) / self._per_second
            if len(self._scheduled) == self._burst:
                ready = max(ready, self._scheduled[0] + GLOBAL_WINDOW_SECONDS)
            wait = ready - now
            if wait > self._max_wait:
                self._refused += 1
                # No user or path: the cap is the server's, not a student's.
                logger.warning(
                    "global_rate_limited",
                    extra={"upstream": self._upstream, "refused_total": self._refused},
                )
                raise RateLimitedError()
            self._tokens = (
                min(
                    float(self._burst),
                    tokens + (ready - start) * self._per_second,
                )
                - 1
            )
            self._updated = ready
            self._scheduled.append(ready)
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
