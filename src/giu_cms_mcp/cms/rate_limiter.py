"""Per-user rate limit toward the CMS.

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
"""

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

REQUESTS_PER_MINUTE = 30
BURST = 10
WINDOW_SECONDS = 60.0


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
