"""Per-user rate limit and global caps toward the CMS and the student portal.

Each user may send at most 30 CMS requests in any 60 seconds, and at most 10
at once (docs/engineering/operations.md#rate-limits). Two rules enforce this
together:

- a token bucket of 10 tokens that refills at 30 per minute, which sets the
  burst;
- a sliding 60-second window of 30 requests, because the bucket alone would
  allow 10 + 30 = 40 requests in the first minute.

A request over the limit waits for its allowance inside a tool call (T143), in the
order the student's requests arrived. The waits of one tool call may add up to
`CALL_MAX_WAIT_SECONDS`, its `WaitBudget`; a request that would need longer is not
sent and raises `RateLimitedError`. Without a budget (`sync`, the portal status tool
and code outside a tool call) `RateLimitedError` comes at once. A refused or
abandoned request uses up nothing. One `SessionPool.get` counts as one request, including the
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
(`next_slot`, `take_slot`). A request waits up to 2 seconds for a slot of a global
cap. Only the CMS requests of a tool call wait longer, if their slot comes within
`CALL_MAX_CAP_WAIT_SECONDS` of the call's start (T158).
"""

import asyncio
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Protocol

logger = logging.getLogger(__name__)

REQUESTS_PER_MINUTE = 30
BURST = 10
WINDOW_SECONDS = 60.0

CALL_MAX_WAIT_SECONDS = 15.0
"""How long the requests of one tool call may wait for the allowance, in total."""
POLL_SECONDS = 0.25
"""A waiting request looks again at least this often, so it moves up soon after one
ahead of it gives up."""
_MIN_PAUSE_SECONDS = 0.01

GLOBAL_REQUESTS_PER_SECOND = 5.0
GLOBAL_MAX_WAIT_SECONDS = 2.0
CALL_MAX_CAP_WAIT_SECONDS = 40.0
"""A tool call waits for slots of the CMS cap until this long after it started."""
GLOBAL_WINDOW_SECONDS = 1.0


class RateLimitedError(Exception):
    """The user hit the per-user rate limit, or the server its global cap.

    The request was not sent. `retry_after` is how many seconds until the allowance
    is enough, when that is known; `server_wide` is True for the global cap, which
    other students' requests can fill.
    """

    code = "rate_limited"

    def __init__(
        self, retry_after: float | None = None, *, server_wide: bool = False
    ) -> None:
        super().__init__("Too many CMS requests in a short time. Try again shortly.")
        self.retry_after = retry_after
        self.server_wide = server_wide


class WaitStopped(Exception):
    """A wait in a worker thread was stopped from outside; nothing was used up."""


class WaitBudget:
    """How much longer the requests of one tool call may wait.

    For the student's allowance, only `RateLimiter` counts in it, with its lock held.
    The time is measured on the time the student had a request waiting
    (`RateLimiter._blocked`), so requests of the call that wait side by side count
    once. For the CMS cap it is a deadline (`cap_wait`).
    """

    def __init__(self, seconds: float | None = None) -> None:
        self._seconds = CALL_MAX_WAIT_SECONDS if seconds is None else seconds
        self._waiting = 0
        self._since = 0.0
        self._cap_until = time.monotonic() + CALL_MAX_CAP_WAIT_SECONDS

    def start(self, at: float) -> None:
        if not self._waiting:
            self._since = at
        self._waiting += 1

    def end(self, at: float) -> None:
        self._waiting -= 1
        if not self._waiting:
            self._seconds -= at - self._since

    def left(self, at: float) -> float:
        waited = at - self._since if self._waiting else 0.0
        return max(0.0, self._seconds - waited)

    def cap_wait(self) -> float:
        """How many seconds the call's next request may wait for the CMS cap: until
        `CALL_MAX_CAP_WAIT_SECONDS` after the call started, and at least what any other
        request may."""
        return max(GLOBAL_MAX_WAIT_SECONDS, self._cap_until - time.monotonic())

    def close(self) -> None:
        """The call is over: nothing it left behind may wait any more."""
        self._seconds = 0.0
        self._cap_until = 0.0


_budget: ContextVar[WaitBudget | None] = ContextVar("rate_limit_budget", default=None)


@contextmanager
def waiting_allowed(budget: WaitBudget | None = None) -> Iterator[WaitBudget]:
    """Let requests sent inside the block wait for the allowance, up to `budget`.

    One block per tool call, so parallel calls each have their own budget.
    """
    budget = budget or WaitBudget()
    token = _budget.set(budget)
    try:
        yield budget
    finally:
        _budget.reset(token)
        budget.close()


def current_wait_budget() -> WaitBudget | None:
    """The budget of the running tool call; None when requests must not wait."""
    return _budget.get()


@dataclass(eq=False)
class _Ticket:
    """One request in its user's queue."""

    waited: bool = False


@dataclass
class _UserState:
    tokens: float
    updated: float
    sent: deque[float] = field(default_factory=deque)
    waiting: list[_Ticket] = field(default_factory=list)
    """The requests waiting for the allowance, first come first."""
    blocked: float = 0.0
    """How long there was a request waiting, up to `blocked_since`."""
    blocked_since: float | None = None


class RateLimiter:
    """Allows each user `per_minute` CMS requests per minute, `burst` at once.

    Safe to use from the event loop (`wait`) and from worker threads
    (`wait_in_thread`) at the same time: both stand in the same queue per user.
    """

    def __init__(
        self,
        *,
        per_minute: int = REQUESTS_PER_MINUTE,
        burst: int = BURST,
        clock: Callable[[], float] = time.monotonic,
        async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        thread_sleep: Callable[[threading.Event, float], bool] = threading.Event.wait,
    ) -> None:
        self._per_minute = per_minute
        self._burst = burst
        self._refill_per_second = per_minute / WINDOW_SECONDS
        self._clock = clock
        self._async_sleep = async_sleep
        self._thread_sleep = thread_sleep
        self._lock = threading.Lock()
        self._users: dict[str, _UserState] = {}

    def acquire(self, user_id: str) -> None:
        """Take one request from `user_id`'s allowance now, without waiting.

        Raises `RateLimitedError`, without using anything up, when the user
        is over the limit or has requests waiting, which come first.
        """
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            wait = self._seconds_until(state, now, len(state.waiting) + 1)
            if state.waiting or wait > 0:
                raise RateLimitedError(wait)
            self._take(state, now)

    async def wait(self, user_id: str, budget: WaitBudget | None) -> bool:
        """`acquire`, waiting on the event loop for up to what `budget` has left.

        Raises `RateLimitedError` as soon as the wait can't fit in the budget, and
        at once when there is none. A cancelled wait leaves the queue and uses up
        nothing. Returns whether the request had to wait.
        """
        if budget is None:
            self.acquire(user_id)
            return False
        ticket = self._join(user_id, budget)
        try:
            while (pause := self._try_take(user_id, ticket, budget)) > 0:
                await self._async_sleep(pause)
        finally:
            self._leave(user_id, ticket, budget)
        return ticket.waited

    def wait_in_thread(
        self, user_id: str, budget: WaitBudget | None, stop: threading.Event
    ) -> bool:
        """`wait` for a worker thread, which cancelling a task doesn't reach.

        Raises `WaitStopped` as soon as `stop` is set, using up nothing.
        """
        if stop.is_set():
            raise WaitStopped()
        if budget is None:
            self.acquire(user_id)
            return False
        ticket = self._join(user_id, budget)
        try:
            while (pause := self._try_take(user_id, ticket, budget)) > 0:
                if self._thread_sleep(stop, pause):
                    raise WaitStopped()
        finally:
            self._leave(user_id, ticket, budget)
        return ticket.waited

    def give_back(self, user_id: str) -> None:
        """Return a request that was taken but not sent."""
        with self._lock:
            state = self._state(user_id, self._clock())
            state.tokens = min(float(self._burst), state.tokens + 1)
            if state.sent:
                # Which one it was doesn't matter; the oldest is the strict choice.
                state.sent.popleft()

    def seconds_until(self, user_id: str, count: int = 1) -> float:
        """How long until `count` more requests may go, after those waiting now."""
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            return self._seconds_until(state, now, len(state.waiting) + count)

    def check(self, user_id: str, budget: WaitBudget | None, count: int = 1) -> None:
        """Raise `RateLimitedError` if `count` more requests can't go in time.

        Without a budget, only if a request of the user is waiting: one that may not
        wait must not queue behind it. Uses up nothing.
        """
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            wait = self._seconds_until(state, now, len(state.waiting) + count)
            if budget is None:
                if state.waiting:
                    raise RateLimitedError(wait)
            elif wait > budget.left(self._blocked(state, now)):
                raise RateLimitedError(wait)

    def out_of_time(self, user_id: str, budget: WaitBudget | None) -> bool:
        """Whether a request queued in `queued` has no time left to wait."""
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            if not state.waiting:
                return False
            return budget is None or budget.left(self._blocked(state, now)) <= 0

    @contextmanager
    def queued(self, user_id: str, budget: WaitBudget | None) -> Iterator[None]:
        """Count the time in the block against `budget`, as far as the user had a
        request waiting for the allowance during it."""
        if budget is None:
            yield
            return
        with self._lock:
            now = self._clock()
            budget.start(self._blocked(self._state(user_id, now), now))
        try:
            yield
        finally:
            with self._lock:
                now = self._clock()
                budget.end(self._blocked(self._state(user_id, now), now))

    @staticmethod
    def _blocked(state: _UserState, now: float) -> float:
        """How long, in total so far, the user had a request waiting."""
        since = now if state.blocked_since is None else state.blocked_since
        return state.blocked + now - since

    def _state(self, user_id: str, now: float) -> _UserState:
        """The user's state at `now`. The lock is held, as in the helpers below."""
        state = self._users.get(user_id)
        if state is None:
            state = _UserState(tokens=float(self._burst), updated=now)
            self._users[user_id] = state
            return state
        state.tokens = min(
            float(self._burst),
            state.tokens + (now - state.updated) * self._refill_per_second,
        )
        state.updated = now
        while state.sent and state.sent[0] <= now - WINDOW_SECONDS:
            state.sent.popleft()
        return state

    def _seconds_until(self, state: _UserState, now: float, count: int) -> float:
        """How long until `count` more requests may go, one after the other."""
        if self._burst < 1 or self._per_minute < 1:
            return math.inf
        wait = 0.0
        missing = count - state.tokens
        if missing > 1e-9:
            wait = missing / self._refill_per_second
        over = len(state.sent) + count - self._per_minute
        if over > len(state.sent):
            wait = max(wait, WINDOW_SECONDS)
        elif over > 0:
            wait = max(wait, state.sent[over - 1] + WINDOW_SECONDS - now)
        return wait

    def _take(self, state: _UserState, now: float) -> None:
        state.tokens -= 1
        state.sent.append(now)

    def _join(self, user_id: str, budget: WaitBudget) -> _Ticket:
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            ticket = _Ticket()
            budget.start(self._blocked(state, now))
            if not state.waiting:
                state.blocked_since = now
            state.waiting.append(ticket)
            return ticket

    def _try_take(self, user_id: str, ticket: _Ticket, budget: WaitBudget) -> float:
        """Take the allowance if it is `ticket`'s turn (0), or how long to pause."""
        with self._lock:
            now = self._clock()
            state = self._state(user_id, now)
            position = state.waiting.index(ticket)
            wait = self._seconds_until(state, now, position + 1)
            if position == 0 and wait <= 0:
                self._take(state, now)
                return 0.0
            if wait > budget.left(self._blocked(state, now)):
                raise RateLimitedError(wait)
            ticket.waited = True
            return max(_MIN_PAUSE_SECONDS, min(wait, POLL_SECONDS))

    def _leave(self, user_id: str, ticket: _Ticket, budget: WaitBudget) -> None:
        with self._lock:
            now = self._clock()
            state = self._users[user_id]
            budget.end(self._blocked(state, now))
            state.waiting.remove(ticket)
            if not state.waiting:
                state.blocked = self._blocked(state, now)
                state.blocked_since = None

    def available(self, user_id: str) -> int:
        """How many requests `user_id` could send now, without using any up.

        Requests already waiting are counted as sent, so `sync` leaves them theirs.
        """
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
            free = min(int(tokens), self._per_minute - recent)
            return max(0, free - len(state.waiting))

    def __repr__(self) -> str:
        return (
            f"RateLimiter(per_minute={self._per_minute}, burst={self._burst}, "
            f"users={len(self._users)})"
        )


class GlobalLimiter(Protocol):
    """What `SessionPool` needs from a global cap: one live slot per request hop.

    `GlobalRateLimiter` (in-process) and `SharedRateBudget` (Postgres, T116) both
    provide it. `max_wait` replaces the limiter's own longest wait for one request;
    `aacquire` says whether the request waited.
    """

    def acquire(self) -> None: ...

    async def aacquire(self, *, max_wait: float | None = None) -> bool: ...

    async def atry_spare(self) -> float | None:
        """Take a slot students don't need now (`spare_retry_at`): None if one was
        taken, else how many seconds until it is worth trying again."""
        ...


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


def spare_retry_at(state: SlotState, now: float, per_second: float) -> float | None:
    """None if course loading may take a slot at `now`; else when to try again (T163).

    It may only when a slot is free now with none booked ahead, and it leaves one
    more free, so a student's own request still goes at once.
    """
    burst = slot_burst(per_second)
    needed = min(2, burst)
    start = now if state.updated is None else max(now, state.updated)
    tokens = _tokens_at(state, start, per_second, burst)
    ready = start if tokens >= needed else start + (needed - tokens) / per_second
    allowed = burst - needed + 1
    if len(state.sends) >= allowed:
        ready = max(ready, state.sends[-allowed] + GLOBAL_WINDOW_SECONDS)
    return None if ready <= now else ready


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

    def reserve(self, max_wait: float | None = None) -> float:
        """Take the next free slot and return how many seconds to wait for it.

        Raises `RateLimitedError`, taking nothing, when that is more than
        `max_wait` seconds away (the limiter's own by default).
        """
        longest = self._max_wait if max_wait is None else max_wait
        with self._lock:
            now = self._clock()
            ready = next_slot(self._state, now, self._per_second)
            wait = ready - now
            if wait > longest:
                self._refused += 1
                # No user or path: the cap is the server's, not a student's.
                logger.warning(
                    "global_rate_limited",
                    extra={"upstream": self._upstream, "refused_total": self._refused},
                )
                raise RateLimitedError(server_wide=True)
            self._state = take_slot(self._state, ready, self._per_second)
            return max(0.0, wait)

    def try_spare(self) -> float | None:
        """Take a slot for course loading (`spare_retry_at`): None if taken, else how
        many seconds until it is worth trying again."""
        with self._lock:
            now = self._clock()
            retry_at = spare_retry_at(self._state, now, self._per_second)
            if retry_at is not None:
                return retry_at - now
            self._state = take_slot(self._state, now, self._per_second)
            return None

    async def atry_spare(self) -> float | None:
        """`try_spare`; it never waits."""
        return self.try_spare()

    def acquire(self) -> None:
        """Wait in this thread for a slot (`reserve`); for code off the event loop."""
        wait = self.reserve()
        if wait > 0:
            self._sleep(wait)

    async def aacquire(self, *, max_wait: float | None = None) -> bool:
        """Wait on the event loop for a slot (`reserve`). True if it waited."""
        wait = self.reserve(max_wait)
        if wait <= 0:
            return False
        await self._async_sleep(wait)
        return True

    def __repr__(self) -> str:
        return (
            f"GlobalRateLimiter(upstream={self._upstream!r}, "
            f"per_second={self._per_second})"
        )
