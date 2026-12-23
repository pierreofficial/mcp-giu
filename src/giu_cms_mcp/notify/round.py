"""One student's check round (T117, D18 decisions 2 and 4).

A round runs the student's due categories together: one unwrap of their copy,
at most one login per system, then each category's check. In order:

1. A session advisory lock per student, so two notifiers never check one student
   at once (the claim's lease keeps their rows apart; this also covers a round
   that outlives the lease and categories claimed at different times).
2. The student must still be `on`; categories they turned off are unscheduled.
3. In quiet hours nothing is fetched: the categories move to the window's end, so
   a change made meanwhile is found, and sent, right after it.
4. `open_round` unwraps the copy (T114); a failure is recorded as `error`.
5. Logins are lazy, one per system. Each NTLM handshake (the first one, and a new
   one if a session expires mid-round) runs under the per-student login lock
   shared with `web`, with the auth flags read first (`auth.login_guard`, T122):
   a system that refused the password is never tried again by either process
   (D18 decision 2.4). A 401 calls `refuse_login` (D04 for the CMS, the flags,
   the copy deleted, `auth_stopped`) before the lock is released, and ends the
   round; after a CMS 401 the portal isn't tried.
6. Each check: news goes to the send queue (`checks.evaluate`); the next check is
   due one cadence later, ±10%, or at the faster cadence of exam seats and the
   transcript while it holds. A closed service is recorded as `closed` and nothing
   is sent (P13 R21); a busy rate budget delays the check (the budget wins over
   the cadence).
7. After a re-arm (T123): "back on" is queued first, and the news of categories
   last checked before the re-arm is held and sent at the end as one message
   (P13 R20, `rearm_summary`), unless a 401 stopped the round again.

Logged per check: `notify_check` with the category, result and duration only.
"""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from datetime import time as day_time
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, Engine, func, select

from giu_cms_mcp.auth.login_guard import LoginGuard
from giu_cms_mcp.auth.notifier_vault import refuse_login
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.kill_switch import CmsPausedError
from giu_cms_mcp.cms.rate_budget import RateBudgetBusy, RateBudgetUnavailable
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.notify.back_on import BACK_ON_CATEGORY, back_on_for
from giu_cms_mcp.notify.checks import (
    Check,
    Item,
    News,
    Student,
    details_for,
    evaluate,
    grouping_for,
    record_delivery,
)
from giu_cms_mcp.notify.copy_key import KeyUnwrapper, open_round
from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import rearm_summary
from giu_cms_mcp.notify.settings import Cadence
from giu_cms_mcp.notify.telegram import Entities, OutgoingMessage, SendQueue
from giu_cms_mcp.portal.client import PortalAuthError, PortalClient, PortalServiceClosed
from giu_cms_mcp.portal.kill_switch import PortalPausedError
from giu_cms_mcp.store.notifications import (
    DEFAULT_QUIET_END,
    DEFAULT_QUIET_START,
    GRADE_CATEGORIES,
    QUIET_HOURS_TIME_ZONE,
    AuthHealth,
    NotifyState,
    RunResult,
    Upstream,
    drop_grade_categories,
    get_auth_health,
    get_notification_settings,
    linked_chat,
    lock_student_login,
    notify_schedule,
    pull_in_checks,
    record_check,
    record_sent,
    schedule_check,
    unschedule_checks,
)
from giu_cms_mcp.store.settings import mark_notify_fast, read_notify_fast
from giu_cms_mcp.store.vault import users

logger = logging.getLogger(__name__)

JITTER = 0.1
"""The next check is due one cadence later, ±10%, so students spread out."""
RATE_LIMITED_RETRY = timedelta(minutes=15)
"""A check the rate budget refused is tried again after this, or its cadence."""
PAUSED_RETRY = timedelta(minutes=5)
"""Categories a kill switch stopped mid-round are claimed again after this."""
BUSY_RETRY = timedelta(minutes=1)
"""Categories of a student another notifier is checking are retried after this."""
QUIET_SPREAD_SECONDS = 600
"""Checks held by quiet hours resume over this many seconds after the window."""
QUIET_TZ = ZoneInfo(QUIET_HOURS_TIME_ZONE)
REARM_SUMMARY_CATEGORY = "rearm_summary"
"""The send queue's category for the summary after a re-arm (T123)."""

AuthRefused = Callable[[Connection, UUID, Upstream, datetime], object]


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def _notifier_policy(health: AuthHealth, upstream: Upstream) -> bool:
    """The notifier logs in only for a student who is `on`, to a system that
    hasn't refused the password since their last sign-in."""
    return health.notify_state is NotifyState.ON and health.may_log_in(upstream)


class AuthStopped(Exception):
    """The student's password must not be tried on `upstream` (any more)."""

    def __init__(self, upstream: Upstream, *, refused: bool) -> None:
        super().__init__(f"Login to {upstream} stopped.")
        self.upstream = upstream
        self.refused = refused


@dataclass
class RoundContext:
    """What every round shares; built once by the service."""

    engine: Engine
    hasher: NotifyHasher
    unwrapper: KeyUnwrapper
    queue: SendQueue
    checks: Mapping[str, Check]
    cadences: Mapping[str, Cadence]
    fast_quiet: timedelta
    cms_client: Callable[[CmsCredentials], CmsClient]
    portal_client: Callable[[CmsCredentials], PortalClient]
    on_auth_refused: AuthRefused = refuse_login
    now: Callable[[], datetime] = utc_now
    rng: random.Random = field(default_factory=random.Random)


@dataclass
class RoundOutcome:
    ran: bool
    """False if the round fetched nothing (busy, off, quiet, no chat or copy)."""
    results: dict[str, RunResult] = field(default_factory=dict)
    reason: str = ""
    logins: int = 0


def quiet_until(
    now: datetime, start: day_time | None, end: day_time | None
) -> datetime | None:
    """The end of the quiet window holding `now`, or None outside it (Cairo time).

    A window may run over midnight (23:00-07:00). Equal times mean no window.
    """
    if start is None or end is None or start == end:
        return None
    local = now.astimezone(QUIET_TZ)
    clock = local.time()
    if start < end:
        if not start <= clock < end:
            return None
        end_day = local.date()
    else:
        if end <= clock < start:
            return None
        end_day = local.date() + timedelta(days=1 if clock >= start else 0)
    return datetime.combine(end_day, end, tzinfo=QUIET_TZ)


def next_due(
    ctx: RoundContext,
    category: str,
    now: datetime,
    fast_since: Mapping[str, datetime],
    result: RunResult,
) -> datetime:
    """When `category` is next due: its cadence, or its faster one while that
    holds (D18 decision 4.1), ±`JITTER`."""
    cadence = ctx.cadences[category]
    interval = cadence.normal
    found = fast_since.get(category)
    if cadence.fast is not None and found is not None and now - found < ctx.fast_quiet:
        interval = cadence.fast
    if result is RunResult.RATE_LIMITED:
        interval = min(interval, RATE_LIMITED_RETRY)
    return now + interval * ctx.rng.uniform(1 - JITTER, 1 + JITTER)


class RoundLock:
    """A session advisory lock on a connection of its own, held for one round."""

    def __init__(self, engine: Engine, user_id: UUID) -> None:
        self._engine = engine
        self._key = func.hashtextextended(f"notify_round:{user_id}", 0)
        self._connection: Connection | None = None

    def acquire(self) -> bool:
        connection = self._engine.connect()
        try:
            locked = connection.execute(
                select(func.pg_try_advisory_lock(self._key))
            ).scalar_one()
            # The session lock outlives the transaction; don't sit idle in one.
            connection.commit()
        except BaseException:
            connection.close()
            raise
        if not locked:
            connection.close()
            return False
        self._connection = connection
        return True

    def release(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            connection.execute(select(func.pg_advisory_unlock(self._key)))
            connection.commit()
        except Exception:
            # Unlocking failed: drop the connection so the session (and its lock)
            # ends rather than going back to the pool still holding it.
            connection.invalidate()
            raise
        finally:
            connection.close()


class RoundSessions:
    """The round's clients, each logged in on first use (one login per system).

    Every NTLM handshake of a client, the first login and any new one after its
    session expires, goes through a `LoginGuard` (T122): under the per-student
    login lock, the student must still be `on` and the system must not have
    refused the password; a 401 calls `ctx.on_auth_refused` before the lock is
    released.
    """

    def __init__(
        self, ctx: RoundContext, user_id: UUID, credentials: CmsCredentials
    ) -> None:
        self._ctx = ctx
        self._user_id = user_id
        self._credentials = credentials
        self._cms: CmsClient | None = None
        self._portal: PortalClient | None = None
        self._guards: dict[Upstream, LoginGuard] = {}
        self._stopped: AuthStopped | None = None

    @property
    def logins(self) -> int:
        """Logins across both systems: one per system logged in to (blocked ones
        don't count), more if a session expired and the client logged in again."""
        return sum(
            max(guard.attempts, 0 if guard.blocked else 1)
            for guard in self._guards.values()
        )

    async def cms(self) -> CmsClient:
        if self._cms is None:
            client = self._ctx.cms_client(self._credentials)
            await self._login(Upstream.CMS, client)
            self._cms = client
        return self._cms

    async def portal(self) -> PortalClient:
        if self._portal is None:
            client = self._ctx.portal_client(self._credentials)
            await self._login(Upstream.PORTAL, client)
            self._portal = client
        return self._portal

    async def _login(
        self, upstream: Upstream, client: CmsClient | PortalClient
    ) -> None:
        try:
            if self._stopped is not None:
                raise self._stopped
            client.guard_logins(self._guard(upstream))
            await asyncio.to_thread(client.login)
        except (CmsAuthError, PortalAuthError):
            client.close()
            raise await self.stopped(upstream) from None
        except BaseException:
            client.close()
            raise

    def _guard(self, upstream: Upstream) -> LoginGuard:
        ctx = self._ctx
        guard = LoginGuard(
            ctx.engine,
            self._user_id,
            upstream,
            policy=_notifier_policy,
            on_refused=ctx.on_auth_refused,
            now=ctx.now,
        )
        self._guards[upstream] = guard
        return guard

    async def stopped(self, upstream: Upstream) -> AuthStopped:
        """`upstream` answered 401: the round stops (for every later login too).

        The guard has recorded a refusal it saw, or sent nothing because the flags
        or the state said no. A 401 it didn't see (no NTLM challenge) is recorded
        here, under the login lock."""
        if self._stopped is not None:
            return self._stopped
        guard = self._guards.get(upstream)
        refused = guard is None or not guard.blocked
        if refused and (guard is None or not guard.refused):
            await asyncio.to_thread(self._record_refused, upstream)
        if refused:
            logger.warning("notify_auth_stopped", extra={"upstream": str(upstream)})
        self._stopped = AuthStopped(upstream, refused=refused)
        return self._stopped

    def _record_refused(self, upstream: Upstream) -> None:
        ctx = self._ctx
        with ctx.engine.begin() as connection:
            lock_student_login(connection, self._user_id)
            ctx.on_auth_refused(connection, self._user_id, upstream, ctx.now())

    def close(self) -> None:
        for client in (self._cms, self._portal):
            if client is not None:
                client.close()
        self._cms = self._portal = None


async def run_round(
    ctx: RoundContext, user_id: UUID, categories: Sequence[str]
) -> RoundOutcome:
    """Check the student's claimed `categories`. One check's failure is recorded
    as its result and logged with its type only; it doesn't stop the others."""
    lock = RoundLock(ctx.engine, user_id)
    if not await asyncio.to_thread(lock.acquire):
        await asyncio.to_thread(
            _reschedule, ctx, user_id, categories, ctx.now() + BUSY_RETRY
        )
        return RoundOutcome(False, reason="busy")
    try:
        return await _locked_round(ctx, user_id, list(categories))
    finally:
        await asyncio.to_thread(lock.release)


@dataclass
class _Plan:
    state: NotifyState | None
    chat_id: int | None
    run: list[str]
    quiet_end: datetime | None
    fast_since: dict[str, datetime]
    back_on: DueWarning | None = None
    """"Notifications are back on", if a re-arm's is still to send (T123)."""
    catch_up: frozenset[str] = frozenset()
    """Categories last checked before the re-arm: their news is held and sent as
    one summary at the end of the round (P13 R20, D18 decision 4)."""
    held: list[tuple[str, News]] = field(default_factory=list)
    show_grade_values: bool = False
    """The student sent /grades on and has grade access (T136)."""


def _catch_up(
    connection: Connection, user_id: UUID, categories: Sequence[str]
) -> frozenset[str]:
    rearmed_at = connection.execute(
        select(users.c.rearmed_at).where(users.c.id == user_id)
    ).scalar_one_or_none()
    if rearmed_at is None or not categories:
        return frozenset()
    rows = connection.execute(
        select(notify_schedule.c.category, notify_schedule.c.last_run_at).where(
            notify_schedule.c.user_id == user_id,
            notify_schedule.c.category.in_(list(categories)),
        )
    ).all()
    return frozenset(
        row.category
        for row in rows
        if row.last_run_at is not None and row.last_run_at < rearmed_at
    )


def _plan(ctx: RoundContext, user_id: UUID, categories: Sequence[str]) -> _Plan:
    now = ctx.now()
    with ctx.engine.begin() as connection:
        health = get_auth_health(connection, user_id)
        wanted = list(categories)
        grades = [category for category in wanted if category in GRADE_CATEGORIES]
        grade_access = _grade_access(connection, user_id)
        if grades and not grade_access:
            # T121 step 5: no grade page is read without grade access; the
            # categories are turned off as when the student turns access off.
            drop_grade_categories(connection, user_id, now)
            wanted = [category for category in wanted if category not in grades]
        settings = get_notification_settings(connection, user_id)
        start: day_time | None = DEFAULT_QUIET_START
        end: day_time | None = DEFAULT_QUIET_END
        if settings is not None:
            off = [
                category for category in wanted if category not in settings.categories
            ]
            if off:
                unschedule_checks(connection, user_id, off)
            wanted = [
                category for category in wanted if category in settings.categories
            ]
            start, end = settings.quiet_start, settings.quiet_end
        return _Plan(
            state=None if health is None else health.notify_state,
            chat_id=linked_chat(connection, user_id),
            run=wanted,
            quiet_end=quiet_until(now, start, end),
            fast_since=read_notify_fast(connection),
            back_on=back_on_for(connection, ctx.hasher, user_id, now),
            catch_up=_catch_up(connection, user_id, wanted),
            show_grade_values=(
                grade_access and settings is not None and settings.show_grade_values
            ),
        )


def _grade_access(connection: Connection, user_id: UUID) -> bool:
    granted = connection.execute(
        select(users.c.grade_access_at).where(users.c.id == user_id)
    ).scalar_one_or_none()
    return granted is not None


def _reschedule(
    ctx: RoundContext, user_id: UUID, categories: Sequence[str], at: datetime
) -> None:
    """Move `categories` to `at`, keeping their last result."""
    with ctx.engine.begin() as connection:
        for category in categories:
            schedule_check(connection, user_id, category, at)


def _record_all(
    ctx: RoundContext,
    user_id: UUID,
    categories: Sequence[str],
    result: RunResult,
    fast_since: Mapping[str, datetime],
) -> None:
    now = ctx.now()
    with ctx.engine.begin() as connection:
        for category in categories:
            due = next_due(ctx, category, now, fast_since, result)
            record_check(connection, user_id, category, result, now, due)


async def _locked_round(
    ctx: RoundContext, user_id: UUID, categories: list[str]
) -> RoundOutcome:
    plan = await asyncio.to_thread(_plan, ctx, user_id, categories)
    if plan.state is not NotifyState.ON:
        return RoundOutcome(False, reason="not_on")
    if plan.back_on is not None:
        _queue_back_on(ctx, plan.back_on)
    known = [category for category in plan.run if category in ctx.checks]
    unknown = [category for category in plan.run if category not in ctx.checks]
    if unknown:
        # No check for these in this build (T118-T121 add them): keep the rows,
        # look again a cadence later, without a login.
        now = ctx.now()
        await asyncio.to_thread(
            _reschedule_each,
            ctx,
            user_id,
            {
                category: now + ctx.cadences[category].normal
                for category in unknown
                if category in ctx.cadences
            },
        )
    if not known:
        return RoundOutcome(False, reason="no_checks")
    if plan.quiet_end is not None:
        resume = plan.quiet_end + timedelta(
            seconds=ctx.rng.uniform(0, QUIET_SPREAD_SECONDS)
        )
        await asyncio.to_thread(_reschedule, ctx, user_id, known, resume)
        return RoundOutcome(False, reason="quiet")
    if plan.chat_id is None:
        await asyncio.to_thread(
            _record_all, ctx, user_id, known, RunResult.ERROR, plan.fast_since
        )
        return RoundOutcome(False, reason="no_chat")
    credentials = await open_round(
        ctx.engine, user_id, ctx.unwrapper, _unwrap_send(ctx)
    )
    if credentials is None:
        await asyncio.to_thread(
            _record_all, ctx, user_id, known, RunResult.ERROR, plan.fast_since
        )
        return RoundOutcome(False, reason="no_copy")
    sessions = RoundSessions(ctx, user_id, credentials)
    del credentials
    outcome = RoundOutcome(True)
    try:
        await _run_checks(ctx, user_id, known, plan, sessions, outcome)
    finally:
        sessions.close()
        outcome.logins = sessions.logins
    return outcome


def _reschedule_each(
    ctx: RoundContext, user_id: UUID, due: Mapping[str, datetime]
) -> None:
    with ctx.engine.begin() as connection:
        for category, at in due.items():
            schedule_check(connection, user_id, category, at)


async def _run_checks(
    ctx: RoundContext,
    user_id: UUID,
    categories: list[str],
    plan: _Plan,
    sessions: RoundSessions,
    outcome: RoundOutcome,
) -> None:
    await _check_each(ctx, user_id, categories, plan, sessions, outcome)
    if outcome.reason != "auth_stopped":
        _queue_catch_up(ctx, user_id, plan)


async def _check_each(
    ctx: RoundContext,
    user_id: UUID,
    categories: list[str],
    plan: _Plan,
    sessions: RoundSessions,
    outcome: RoundOutcome,
) -> None:
    portal_paused = False
    for index, category in enumerate(categories):
        if portal_paused and ctx.checks[category].upstream is Upstream.PORTAL:
            await asyncio.to_thread(
                _reschedule, ctx, user_id, [category], ctx.now() + PAUSED_RETRY
            )
            continue
        try:
            outcome.results[category] = await _run_check(
                ctx, user_id, category, plan, sessions
            )
        except AuthStopped:
            await asyncio.to_thread(
                _record_all,
                ctx,
                user_id,
                categories[index:],
                RunResult.ERROR,
                plan.fast_since,
            )
            outcome.reason = "auth_stopped"
            return
        except PortalPausedError:
            portal_paused = True
            await asyncio.to_thread(
                _reschedule, ctx, user_id, [category], ctx.now() + PAUSED_RETRY
            )
        except CmsPausedError:
            # The CMS or all notifications were paused: stop the round here.
            await asyncio.to_thread(
                _reschedule, ctx, user_id, categories[index:], ctx.now() + PAUSED_RETRY
            )
            outcome.reason = "paused"
            return


def _unwrap_send(ctx: RoundContext) -> Callable[[int, str], Awaitable[object]]:
    async def send(chat_id: int, text: str) -> bool:
        return ctx.queue.put(OutgoingMessage(chat_id, text, "unwrap_failed"))

    return send


async def _run_check(
    ctx: RoundContext,
    user_id: UUID,
    category: str,
    plan: _Plan,
    sessions: RoundSessions,
) -> RunResult:
    check = ctx.checks[category]
    started = time.monotonic()
    news: list[News] = []
    try:
        items = await check.fetch(sessions)
    except (AuthStopped, CmsPausedError):
        raise
    except CmsAuthError:
        # A new login mid-round (the session expired) got a 401.
        raise await sessions.stopped(Upstream.CMS) from None
    except PortalAuthError:
        raise await sessions.stopped(Upstream.PORTAL) from None
    except Exception as exc:  # noqa: BLE001 - one check's failure is its result
        result = _failed(category, exc)
    else:
        result, news = await asyncio.to_thread(
            _store_result, ctx, user_id, category, items, plan
        )
        try:
            news = await _detailed(ctx, user_id, check, sessions, plan, items, news)
        except (AuthStopped, CmsPausedError):
            raise
        except CmsAuthError:
            raise await sessions.stopped(Upstream.CMS) from None
        except Exception as exc:  # noqa: BLE001 - news found again next check
            result, news = _failed(category, exc), []
    if news:
        if category in plan.catch_up:
            plan.held.extend((category, item) for item in news)
        else:
            _queue_news(ctx, user_id, category, plan, news)
    if result not in (RunResult.OK, RunResult.BASELINE):
        await asyncio.to_thread(
            _record_all, ctx, user_id, [category], result, plan.fast_since
        )
    logger.info(
        "notify_check",
        extra={
            "category": category,
            "result": str(result),
            "duration_ms": round((time.monotonic() - started) * 1000),
        },
    )
    return result


def _failed(category: str, exc: Exception) -> RunResult:
    """The result of a check that raised `exc`, logged with its type only."""
    if isinstance(exc, PortalServiceClosed):
        return RunResult.CLOSED
    if isinstance(exc, (RateBudgetBusy, RateBudgetUnavailable)):
        return RunResult.RATE_LIMITED
    logger.warning(
        "notify_check_failed",
        extra={"category": category, "error": type(exc).__name__},
    )
    return RunResult.ERROR


async def _detailed(
    ctx: RoundContext,
    user_id: UUID,
    check: Check,
    sessions: RoundSessions,
    plan: _Plan,
    items: Sequence[Item],
    news: list[News],
) -> list[News]:
    """`news` with the messages the check's `details` gives, read only for news
    that will be queued now (`details_for`, T119)."""
    details = details_for(check)
    if details is None or plan.chat_id is None:
        return news
    fresh = {item.key for item in news if not ctx.queue.is_pending(item.event_key)}
    if not fresh:
        return news
    found = await details(
        sessions,
        Student(user_id, ctx.engine, ctx.now),
        [item for item in items if item.key in fresh],
    )
    messages = {item.key: item.message for item in found}
    return [
        replace(item, message=messages[item.key]) if item.key in messages else item
        for item in news
    ]


def _store_result(
    ctx: RoundContext,
    user_id: UUID,
    category: str,
    items: Sequence[Item],
    plan: _Plan,
) -> tuple[RunResult, list[News]]:
    """Evaluate, switch on the faster cadence after a change, record the check:
    one transaction."""
    now = ctx.now()
    with ctx.engine.begin() as connection:
        evaluation = evaluate(connection, ctx.hasher, user_id, category, items, now=now)
        cadence = ctx.cadences[category]
        if (
            cadence.fast is not None
            and evaluation.result is RunResult.OK
            and evaluation.changed
        ):
            mark_notify_fast(connection, category, now)
            plan.fast_since[category] = now
            pull_in_checks(connection, category, now + cadence.fast)
        due = next_due(ctx, category, now, plan.fast_since, evaluation.result)
        record_check(connection, user_id, category, evaluation.result, now, due)
    return evaluation.result, evaluation.news


def _queue_news(
    ctx: RoundContext,
    user_id: UUID,
    category: str,
    plan: _Plan,
    news: Sequence[News],
) -> None:
    chat_id = plan.chat_id
    if chat_id is None:
        return
    fresh = [item for item in news if not ctx.queue.is_pending(item.event_key)]
    grouping = grouping_for(ctx.checks[category], show_values=plan.show_grade_values)
    for outgoing in grouping(fresh):
        ctx.queue.put(
            OutgoingMessage(
                chat_id,
                outgoing.text,
                category,
                event_keys=tuple(item.event_key for item in outgoing.news),
                on_sent=_delivery(ctx, user_id, category, outgoing.news),
                entities=outgoing.entities,
            )
        )


def _delivery(
    ctx: RoundContext, user_id: UUID, category: str, news: tuple[News, ...]
) -> Callable[[], Awaitable[None]]:
    async def on_sent() -> None:
        await asyncio.to_thread(
            record_delivery, ctx.engine, user_id, category, news, ctx.now
        )

    return on_sent


def _queue_back_on(ctx: RoundContext, message: DueWarning) -> None:
    def write() -> None:
        with ctx.engine.begin() as connection:
            record_sent(connection, message.user_id, message.event_key, ctx.now())

    async def on_sent() -> None:
        await asyncio.to_thread(write)

    ctx.queue.put(
        OutgoingMessage(
            message.chat_id,
            message.text,
            BACK_ON_CATEGORY,
            (message.event_key,),
            on_sent=on_sent,
        )
    )


def _queue_catch_up(ctx: RoundContext, user_id: UUID, plan: _Plan) -> None:
    """What changed while notifications were stopped, as one message (P13 R20):
    one item's own message, or `rearm_summary` with a line per item and no grade."""
    held = [
        (category, item)
        for category, item in plan.held
        if not ctx.queue.is_pending(item.event_key)
    ]
    plan.held.clear()
    if plan.chat_id is None or not held:
        return
    entities: Entities = ()
    if len(held) == 1:
        category, item = held[0]
        grouping = grouping_for(
            ctx.checks[category], show_values=plan.show_grade_values
        )
        outgoing = grouping([item])[0]
        text, entities = outgoing.text, outgoing.entities
    else:
        text = rearm_summary([item.line for _, item in held])
    by_category: dict[str, list[News]] = {}
    for category, item in held:
        by_category.setdefault(category, []).append(item)

    async def on_sent() -> None:
        for category, news in by_category.items():
            await asyncio.to_thread(
                record_delivery, ctx.engine, user_id, category, news, ctx.now
            )

    ctx.queue.put(
        OutgoingMessage(
            plan.chat_id,
            text,
            REARM_SUMMARY_CATEGORY,
            event_keys=tuple(item.event_key for _, item in held),
            on_sent=on_sent,
            entities=entities,
        )
    )
