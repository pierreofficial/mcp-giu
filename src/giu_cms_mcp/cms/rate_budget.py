"""One rate budget per upstream, shared by `web` and the notifier (T116, D18 decision 5).

The global caps of T059 (5 requests a second toward the CMS and 5 toward the
portal, counted per hop) become global across processes: every request takes its
slot from one `rate_budget` row per upstream in Postgres, locked with `SELECT ...
FOR UPDATE`, with the same token bucket and sliding one-second window as
`GlobalRateLimiter` (`next_slot`, `take_slot`). Times come from the Postgres clock
(`clock_timestamp()`, read after the lock), so the processes agree on them.

Two priorities:

- **Live** requests (`web`, a student is waiting) book the next slot, also one
  ahead, and wait for it: up to 2 seconds, or longer when the caller says so
  (`max_wait`; the CMS requests of a tool call do, T158). Else they get
  `RateLimitedError`.
- **Background** requests (the notifier, `priority=Priority.BACKGROUND`) only take a
  slot that is free now, never one ahead, and only while live requests used less than
  half the cap in the last second (slots they booked ahead included). They also stay
  within their own cap, `NOTIFY_CMS_RPS` and `NOTIFY_PORTAL_RPS` (2.5 a second by
  default), with the same bucket-and-window rules. Otherwise they wait and try again,
  up to a timeout, then get `RateBudgetBusy`. As the window counts whole requests,
  a cap of 2.5 lets at most 2 through in any one second.

So live requests always have at least the other half of the cap, and take all of it
when the notifier is quiet.

If Postgres can't be reached (connection, lock or statement timeout), live requests
fall back to the process's own `GlobalRateLimiter` for `FALLBACK_SECONDS` before
trying the database again, and background requests get `RateBudgetUnavailable`
until it answers again.
"""

import asyncio
import logging
import math
import os
import threading
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, cast

import psycopg
from sqlalchemy import Engine
from sqlalchemy import create_engine as sqlalchemy_create_engine
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.cms.rate_limiter import (
    GLOBAL_MAX_WAIT_SECONDS,
    GLOBAL_REQUESTS_PER_SECOND,
    GLOBAL_WINDOW_SECONDS,
    GlobalRateLimiter,
    RateLimitedError,
    SlotState,
    next_slot,
    slot_burst,
    spare_retry_at,
    take_slot,
)
from giu_cms_mcp.config import ConfigError, Settings
from giu_cms_mcp.store.db import sqlalchemy_url
from giu_cms_mcp.store.notifications import Upstream

logger = logging.getLogger(__name__)

CMS_GLOBAL_RPS_VARIABLE = "GIU_CMS_GLOBAL_RPS"
PORTAL_GLOBAL_RPS_VARIABLE = "GIU_PORTAL_GLOBAL_RPS"
NOTIFY_CMS_RPS_VARIABLE = "NOTIFY_CMS_RPS"
NOTIFY_PORTAL_RPS_VARIABLE = "NOTIFY_PORTAL_RPS"

BACKGROUND_REQUESTS_PER_SECOND = 2.5
"""Default `NOTIFY_CMS_RPS` and `NOTIFY_PORTAL_RPS` (D18 decision 5)."""
BACKGROUND_TIMEOUT_SECONDS = 30.0
"""How long a background request waits for a slot by default."""
FALLBACK_SECONDS = 10.0
"""After a database error, how long live requests use the in-process cap before the
database is tried again, and background requests get `RateBudgetUnavailable` at once."""
MIN_RETRY_SECONDS = 0.01
"""The shortest a waiting background request sleeps before it tries again."""

CONNECT_TIMEOUT_SECONDS = 2
LOCK_TIMEOUT_MS = 1000
STATEMENT_TIMEOUT_MS = 2000
POOL_SIZE = 4
POOL_MAX_OVERFLOW = 4
POOL_TIMEOUT_SECONDS = 1.0


class Priority(StrEnum):
    """Who is waiting for the request: a student (`live`) or nobody (`background`)."""

    LIVE = "live"
    BACKGROUND = "background"


class RateBudgetBusy(Exception):
    """No background slot became free within the timeout; nothing was sent."""

    code = "rate_budget_busy"


class RateBudgetUnavailable(Exception):
    """The shared budget's database can't be reached; background requests get nothing."""

    code = "rate_budget_unavailable"


class _Broken(Exception):
    """The connection died; worth one more try on a new one."""


_DATABASE_ERRORS = (SQLAlchemyError, psycopg.Error, RateBudgetUnavailable, _Broken)
"""What makes live requests fall back and background requests stop: no connection,
a lock or statement timeout, a pool timeout, or no row for the upstream."""


@dataclass(frozen=True)
class BackgroundStats:
    """This process's background requests since the last `take_background_stats`
    (T126): slots taken, how many of those first had to wait, and how many gave up
    with `RateBudgetBusy`."""

    slots: int = 0
    waited: int = 0
    busy: int = 0


@dataclass(frozen=True)
class RateBudgetSettings:
    """The caps per upstream, in requests per second, for every process."""

    cms_rps: float = GLOBAL_REQUESTS_PER_SECOND
    """`GIU_CMS_GLOBAL_RPS`: all CMS requests (T059)."""
    portal_rps: float = GLOBAL_REQUESTS_PER_SECOND
    """`GIU_PORTAL_GLOBAL_RPS`: all student portal requests (T059)."""
    notify_cms_rps: float = BACKGROUND_REQUESTS_PER_SECOND
    """`NOTIFY_CMS_RPS`: background CMS requests (T116)."""
    notify_portal_rps: float = BACKGROUND_REQUESTS_PER_SECOND
    """`NOTIFY_PORTAL_RPS`: background portal requests (T116)."""


def load_rate_budget_settings(
    environ: Mapping[str, str] | None = None,
) -> RateBudgetSettings:
    """Read `GIU_CMS_GLOBAL_RPS`, `GIU_PORTAL_GLOBAL_RPS`, `NOTIFY_CMS_RPS` and
    `NOTIFY_PORTAL_RPS` from `environ` (default: the process environment).

    `web` and the notifier must see the same global caps. An empty variable counts as
    unset. Raises `ConfigError` naming an invalid variable.
    """
    env = os.environ if environ is None else environ
    return RateBudgetSettings(
        cms_rps=parse_rps(env, CMS_GLOBAL_RPS_VARIABLE, GLOBAL_REQUESTS_PER_SECOND),
        portal_rps=parse_rps(
            env, PORTAL_GLOBAL_RPS_VARIABLE, GLOBAL_REQUESTS_PER_SECOND
        ),
        notify_cms_rps=parse_rps(
            env, NOTIFY_CMS_RPS_VARIABLE, BACKGROUND_REQUESTS_PER_SECOND
        ),
        notify_portal_rps=parse_rps(
            env, NOTIFY_PORTAL_RPS_VARIABLE, BACKGROUND_REQUESTS_PER_SECOND
        ),
    )


def parse_rps(env: Mapping[str, str], name: str, default: float) -> float:
    """The positive requests-per-second number in `env[name]`, or `default`."""
    value = env.get(name, "").strip()
    if not value:
        return default
    try:
        rate = float(value)
    except ValueError:
        rate = math.nan
    if not 0 < rate < math.inf:
        raise ConfigError(f"{name} must be a positive number of requests per second.")
    return rate


def create_budget_engine(settings: Settings) -> Engine:
    """A small engine for `DATABASE_URL` that only the rate budget uses.

    A live request pays for every round trip, so connections are not pinged on
    checkout; a dead one is replaced and the reservation tried once more
    (`SharedRateBudget`). They run in autocommit mode: the budget sends its own
    `BEGIN` and `COMMIT`, pipelined with its statements. The timeouts keep a sick
    database from holding a request for long: it then falls back to the in-process
    cap. Kept apart from the main engine so a busy main pool never delays a slot.
    """
    return sqlalchemy_create_engine(
        sqlalchemy_url(settings),
        hide_parameters=True,
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=False,
        pool_size=POOL_SIZE,
        max_overflow=POOL_MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_SECONDS,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            "options": (
                f"-c lock_timeout={LOCK_TIMEOUT_MS}"
                f" -c statement_timeout={STATEMENT_TIMEOUT_MS}"
            ),
        },
    )


_COLUMNS = (
    "tokens",
    "tokens_at",
    "sends",
    "live_sends",
    "background_tokens",
    "background_tokens_at",
    "background_sends",
    "live_refused",
)

# `clock_timestamp()` is read in the outer query, so after the row lock is granted:
# a reservation that waited for the lock still sees the time it actually holds it.
_LOCK_ROW = (
    "WITH locked AS ("
    " SELECT * FROM rate_budget WHERE upstream = %(upstream)s FOR UPDATE"
    f") SELECT {', '.join(_COLUMNS)},"
    " extract(epoch FROM clock_timestamp())::float8 FROM locked"
)
_TAKE_LIVE = (
    "UPDATE rate_budget SET tokens = %(tokens)s, tokens_at = %(tokens_at)s,"
    " sends = %(sends)s, live_sends = %(live_sends)s, live_sent = live_sent + 1"
    " WHERE upstream = %(upstream)s"
)
# Course loading (T163). Not in `live_sends`: those are students' requests, which the
# notifier gives way to.
_TAKE_SPARE = (
    "UPDATE rate_budget SET tokens = %(tokens)s, tokens_at = %(tokens_at)s,"
    " sends = %(sends)s, live_sent = live_sent + 1"
    " WHERE upstream = %(upstream)s"
)
_REFUSE_LIVE = (
    "UPDATE rate_budget SET live_refused = live_refused + 1"
    " WHERE upstream = %(upstream)s"
)
_TAKE_BACKGROUND = (
    "UPDATE rate_budget SET tokens = %(tokens)s, tokens_at = %(tokens_at)s,"
    " sends = %(sends)s, background_tokens = %(background_tokens)s,"
    " background_tokens_at = %(background_tokens_at)s,"
    " background_sends = %(background_sends)s,"
    " background_sent = background_sent + 1"
    " WHERE upstream = %(upstream)s"
)


@dataclass(frozen=True)
class _Row:
    total: SlotState
    live_sends: tuple[float, ...]
    background: SlotState
    live_refused: int
    now: float


def _row(values: Sequence[Any]) -> _Row:
    (
        tokens,
        tokens_at,
        sends,
        live_sends,
        background_tokens,
        background_tokens_at,
        background_sends,
        live_refused,
        now,
    ) = values
    return _Row(
        total=_state(tokens, tokens_at, sends),
        live_sends=tuple(live_sends),
        background=_state(background_tokens, background_tokens_at, background_sends),
        live_refused=live_refused,
        now=now,
    )


_Update = tuple[str, dict[str, Any]] | None
"""The statement that saves a decision, and its parameters; None saves nothing."""


def _state(tokens: Any, tokens_at: Any, sends: Any) -> SlotState:
    return SlotState(tokens=tokens, updated=tokens_at, sends=tuple(sends))


def background_retry_at(
    *,
    total: SlotState,
    live_sends: tuple[float, ...],
    background: SlotState,
    now: float,
    per_second: float,
    background_per_second: float,
) -> float | None:
    """None if a background request may be sent at `now`; else when to try again.

    It may when a slot is free now with none booked ahead (`total`), live requests
    took fewer than half of `per_second` slots in the last second (`live_sends`,
    booked slots included), and its own cap allows it (`background`).
    """
    retry = max(
        next_slot(total, now, per_second),
        next_slot(background, now, background_per_second),
    )
    recent = sorted(sent for sent in live_sends if sent > now - GLOBAL_WINDOW_SECONDS)
    allowed = math.ceil(per_second / 2) - 1
    if len(recent) > allowed:
        retry = max(retry, recent[len(recent) - allowed - 1] + GLOBAL_WINDOW_SECONDS)
    return None if retry <= now else retry


class SharedRateBudget:
    """One upstream's cap across every process, through its `rate_budget` row (T116).

    `acquire()` and `aacquire()` are live by default, like `GlobalRateLimiter`, so
    `SessionPool` takes it as its global limiter. Background callers pass
    `priority=Priority.BACKGROUND` and a `timeout`; see the module docstring.
    `fallback` is the in-process cap live requests use while the database can't be
    reached; without one, they get `RateBudgetUnavailable` too.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        upstream: Upstream | str,
        per_second: float = GLOBAL_REQUESTS_PER_SECOND,
        background_per_second: float = BACKGROUND_REQUESTS_PER_SECOND,
        max_wait: float = GLOBAL_MAX_WAIT_SECONDS,
        fallback: GlobalRateLimiter | None = None,
        fallback_seconds: float = FALLBACK_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        for name, rate in (
            ("per_second", per_second),
            ("background_per_second", background_per_second),
        ):
            if not rate > 0 or math.isinf(rate):
                raise ValueError(f"{name} must be a positive number")
        self._engine = engine
        self._upstream = str(upstream)
        self._per_second = per_second
        self._background_per_second = background_per_second
        self._max_wait = max_wait
        self._fallback = fallback
        self._fallback_seconds = fallback_seconds
        self._clock = clock
        self._sleep = sleep
        self._async_sleep = async_sleep
        self._lock = threading.Lock()
        self._down_until: float | None = None
        self._stats = BackgroundStats()

    @property
    def per_second(self) -> float:
        """The cap, in requests per second."""
        return self._per_second

    @property
    def background_per_second(self) -> float:
        """The background cap, in requests per second."""
        return self._background_per_second

    def take_background_stats(self) -> BackgroundStats:
        """The background counts since the last call, which start again at zero."""
        with self._lock:
            stats, self._stats = self._stats, BackgroundStats()
        return stats

    def _count_background(self, *, slot: bool, waited: bool) -> None:
        with self._lock:
            stats = self._stats
            self._stats = BackgroundStats(
                slots=stats.slots + slot,
                waited=stats.waited + (slot and waited),
                busy=stats.busy + (not slot),
            )

    @property
    def upstream(self) -> str:
        """`cms` or `portal`."""
        return self._upstream

    # Live

    def reserve(self, max_wait: float | None = None) -> float:
        """Take the next live slot and return how many seconds to wait for it.

        Raises `RateLimitedError`, taking nothing, when that is more than `max_wait`
        seconds away (the budget's own by default). Uses the in-process fallback
        while the database can't be reached.
        """
        longest = self._max_wait if max_wait is None else max_wait
        if self._database_down():
            return self._fallback_reserve(longest)
        try:
            wait = self._run(lambda row: self._reserve_live(row, longest))
        except _DATABASE_ERRORS as exc:
            self._went_down(exc)
            return self._fallback_reserve(longest)
        if wait is None:
            raise RateLimitedError(server_wide=True)
        return wait

    def acquire(
        self,
        *,
        priority: Priority = Priority.LIVE,
        timeout: float = BACKGROUND_TIMEOUT_SECONDS,
    ) -> None:
        """Wait in this thread for a slot; for code off the event loop.

        Live (default): `reserve`, then sleep until the slot. Background: wait for a
        slot for up to `timeout` seconds, then raise `RateBudgetBusy`; raises
        `RateBudgetUnavailable` while the database can't be reached.
        """
        if priority == Priority.LIVE:
            wait = self.reserve()
            if wait > 0:
                self._sleep(wait)
            return
        deadline = self._clock() + timeout
        waited = False
        while True:
            retry = self._try_background()
            if retry is None:
                self._count_background(slot=True, waited=waited)
                return
            remaining = deadline - self._clock()
            if remaining <= 0:
                self._count_background(slot=False, waited=True)
                raise RateBudgetBusy()
            waited = True
            self._sleep(min(max(retry, MIN_RETRY_SECONDS), remaining))

    async def aacquire(
        self,
        *,
        priority: Priority = Priority.LIVE,
        timeout: float = BACKGROUND_TIMEOUT_SECONDS,
        max_wait: float | None = None,
    ) -> bool:
        """`acquire` on the event loop: the database call runs in a worker thread.

        True if the request waited. `max_wait` is for live requests, as in `reserve`.
        """
        if priority == Priority.LIVE:
            wait = await asyncio.to_thread(self.reserve, max_wait)
            if wait > 0:
                await self._async_sleep(wait)
            return wait > 0
        deadline = self._clock() + timeout
        waited = False
        while True:
            retry = await asyncio.to_thread(self._try_background)
            if retry is None:
                self._count_background(slot=True, waited=waited)
                return waited
            remaining = deadline - self._clock()
            if remaining <= 0:
                self._count_background(slot=False, waited=True)
                raise RateBudgetBusy()
            waited = True
            await self._async_sleep(min(max(retry, MIN_RETRY_SECONDS), remaining))

    async def atry_spare(self) -> float | None:
        """Take a slot students don't need now (T163, `spare_retry_at`): None if
        taken, else how many seconds until it is worth trying again.

        Raises `RateBudgetUnavailable` while the database can't be reached: course
        loading then stops instead of using the in-process fallback.
        """
        return await asyncio.to_thread(self._try_spare)

    def _try_spare(self) -> float | None:
        if self._database_down():
            raise RateBudgetUnavailable()
        try:
            return self._run(self._take_spare)
        except _DATABASE_ERRORS as exc:
            self._went_down(exc)
            raise RateBudgetUnavailable() from None

    # Database

    def _run[T](self, decide: Callable[[_Row], tuple[T, _Update]]) -> T:
        """Lock the row, `decide`, save, in one transaction and two round trips.

        A connection found dead (the database restarted) is dropped and the
        transaction tried once more on a new one.
        """
        try:
            return self._transaction(decide)
        except _Broken:
            return self._transaction(decide)

    def _transaction[T](self, decide: Callable[[_Row], tuple[T, _Update]]) -> T:
        pooled = self._engine.raw_connection()
        try:
            connection = cast(psycopg.Connection[Any], pooled.driver_connection)
            params = {"upstream": self._upstream}
            # Pipelined: BEGIN and the locking SELECT go out together, then the
            # UPDATE and COMMIT, so the row is locked for about one round trip.
            with connection.pipeline() as pipeline:
                connection.execute("BEGIN")
                cursor = connection.execute(_LOCK_ROW, params)
                pipeline.sync()
                values = cursor.fetchone()
                if values is None:
                    raise RateBudgetUnavailable()
                result, save = decide(_row(values))
                if save is not None:
                    statement, values_to_save = save
                    connection.execute(statement, {**params, **values_to_save})
                connection.execute("COMMIT")
        except psycopg.Error as exc:
            broken = connection.broken
            pooled.invalidate()
            if broken:
                raise _Broken() from exc
            raise
        except BaseException:
            pooled.invalidate()
            raise
        else:
            pooled.close()
        return result

    def _reserve_live(self, row: _Row, max_wait: float) -> tuple[float | None, _Update]:
        ready = next_slot(row.total, row.now, self._per_second)
        wait = ready - row.now
        if wait > max_wait:
            # No user or path: the cap is the server's, not a student's.
            logger.warning(
                "global_rate_limited",
                extra={
                    "upstream": self._upstream,
                    "refused_total": row.live_refused + 1,
                },
            )
            return None, (_REFUSE_LIVE, {})
        taken = take_slot(row.total, ready, self._per_second)
        burst = slot_burst(self._per_second)
        return max(0.0, wait), (
            _TAKE_LIVE,
            {
                "tokens": taken.tokens,
                "tokens_at": taken.updated,
                "sends": list(taken.sends),
                "live_sends": [*row.live_sends, ready][-burst:],
            },
        )

    def _take_spare(self, row: _Row) -> tuple[float | None, _Update]:
        retry_at = spare_retry_at(row.total, row.now, self._per_second)
        if retry_at is not None:
            return retry_at - row.now, None
        taken = take_slot(row.total, row.now, self._per_second)
        return None, (
            _TAKE_SPARE,
            {
                "tokens": taken.tokens,
                "tokens_at": taken.updated,
                "sends": list(taken.sends),
            },
        )

    def _try_background(self) -> float | None:
        """None if a background slot was taken; else seconds until it is worth trying
        again. Raises `RateBudgetUnavailable`."""
        if self._database_down():
            raise RateBudgetUnavailable()
        try:
            return self._run(self._take_background)
        except _DATABASE_ERRORS as exc:
            self._went_down(exc)
            raise RateBudgetUnavailable() from None

    def _take_background(self, row: _Row) -> tuple[float | None, _Update]:
        retry_at = background_retry_at(
            total=row.total,
            live_sends=row.live_sends,
            background=row.background,
            now=row.now,
            per_second=self._per_second,
            background_per_second=self._background_per_second,
        )
        if retry_at is not None:
            return retry_at - row.now, None
        taken = take_slot(row.total, row.now, self._per_second)
        own = take_slot(row.background, row.now, self._background_per_second)
        return None, (
            _TAKE_BACKGROUND,
            {
                "tokens": taken.tokens,
                "tokens_at": taken.updated,
                "sends": list(taken.sends),
                "background_tokens": own.tokens,
                "background_tokens_at": own.updated,
                "background_sends": list(own.sends),
            },
        )

    # Fallback

    def _database_down(self) -> bool:
        with self._lock:
            if self._down_until is None:
                return False
            if self._clock() < self._down_until:
                return True
            self._down_until = None
            return False

    def _went_down(self, exc: Exception) -> None:
        with self._lock:
            self._down_until = self._clock() + self._fallback_seconds
        # The class only: driver messages may quote connection details.
        logger.warning(
            "rate_budget_unavailable",
            extra={"upstream": self._upstream, "error": type(exc).__name__},
        )

    def _fallback_reserve(self, max_wait: float) -> float:
        if self._fallback is None:
            raise RateBudgetUnavailable()
        return self._fallback.reserve(max_wait)

    def __repr__(self) -> str:
        return (
            f"SharedRateBudget(upstream={self._upstream!r}, "
            f"per_second={self._per_second}, "
            f"background_per_second={self._background_per_second})"
        )
