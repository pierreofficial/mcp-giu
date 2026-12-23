"""`mcp-giu notifier`: the notifications service (T117, D18 decisions 3-5).

One process runs three loops until SIGTERM or SIGINT:

- the scheduler (`notify.scheduler`), which claims due checks and runs rounds;
- the send queue (`notify.telegram.SendQueue`), which sends at Telegram's rates;
- the long poll of the bot's messages (`getUpdates`), answered by the bot's
  commands (`notify.bot.BotCommands`, T115) through the send queue.

At start-up, under an advisory lock so two instances don't both do it, the
deployed public key is checked against Key Vault (T111 F8) and copies wrapped
with an older key version are re-wrapped (T114). Every hour, and at start-up,
it checks that no webhook is set (a webhook would hide every message from
`getUpdates`) and queues the connection-expiry warnings due (`notify.expiry`),
each recorded as sent once Telegram accepted it. Every minute it queues the
level 1 alerts due (`notify.auth_alert`, T122): a 401 seen by the notifier or by
`web` stopped the student's notifications, the "back on" message after a
re-arm, and the password expiry warnings 7, 3 and 1 days before the estimate
(`notify.password_expiry`, T123). Every minute it also logs `notify_budget`,
its background use of each rate budget and its heartbeat (T126).
A send Telegram refuses with 403
(the student blocked the bot) unlinks the chat, as `/unlink` does.

Three switches stop it (operations.md#kill-switch): `notifications_paused` (and
`NOTIFICATIONS_PAUSED`) stops claims, logins, requests and sends; `cms_paused`
stops claims, logins and requests; `portal_paused` stops the portal ones. Each
is read again at most every second, so it takes effect within one round.

Its environment has no CMS credential, no `hmac-key` and no `GIU_*` variable
but the two global rate caps (T111 F1, `notify.settings`).
"""

import asyncio
import contextlib
import logging
import os
import signal
import sys
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import Engine, func, select

from giu_cms_mcp.cms.allow_list import CMS_HOST
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import (
    CONNECT_TIMEOUT_SECONDS,
    CmsPausedError,
    KillSwitch,
)
from giu_cms_mcp.cms.rate_budget import SharedRateBudget, create_budget_engine
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import ConfigError, PasswordCycle
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.notify.allow_list import Budget, NotifierTransport
from giu_cms_mcp.notify.announcement_changes import AnnouncementChangesCheck
from giu_cms_mcp.notify.attendance_and_seats import attendance_and_seat_checks
from giu_cms_mcp.notify.auth_alert import PASSWORD_STOPPED_CATEGORY, due_password_alerts
from giu_cms_mcp.notify.back_on import BACK_ON_CATEGORY, due_back_on
from giu_cms_mcp.notify.bot import BotCommands, BotUpdate
from giu_cms_mcp.notify.checks import Check
from giu_cms_mcp.notify.cms_feed import CmsFeedCheck
from giu_cms_mcp.notify.copy_key import (
    NotifierKeys,
    check_deployed_key,
    load_notifier_keys,
    rewrap_copies,
)
from giu_cms_mcp.notify.expiry import EXPIRY_CATEGORY, DueWarning, due_expiry_warnings
from giu_cms_mcp.notify.grade_checks import adjust_course_grades_cadence, grade_checks
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.password_expiry import (
    PASSWORD_EXPIRY_CATEGORY,
    due_password_warnings,
)
from giu_cms_mcp.notify.round import RoundContext, utc_now
from giu_cms_mcp.notify.scheduler import Scheduler
from giu_cms_mcp.notify.settings import NotifierSettings, load_notifier_settings
from giu_cms_mcp.notify.telegram import (
    Entities,
    OutgoingMessage,
    SendQueue,
    TelegramApi,
    TelegramUpdate,
    UpdateHandler,
    check_webhook,
    poll_updates,
)
from giu_cms_mcp.portal.allow_list import PORTAL_HOST
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.notifications import Category, Upstream, record_sent
from giu_cms_mcp.store.settings import (
    NOTIFICATIONS_PAUSED,
    read_cms_paused,
    read_flag,
    read_portal_paused,
)

logger = logging.getLogger(__name__)

PERIODIC_INTERVAL = timedelta(hours=1)
PASSWORD_ALERT_INTERVAL = timedelta(minutes=1)
"""How often the level 1 alerts due are looked for (T122)."""
BUDGET_REPORT_INTERVAL = timedelta(minutes=1)
"""How often `notify_budget` (the heartbeat, T126) is logged."""
STARTUP_LOCK = "notifier_startup"
COMMAND_CATEGORY = "command"
"""The send queue's category for the bot's replies (logged if one is dropped)."""


class NotificationsPausedError(CmsPausedError):
    """`notifications_paused` is on: the notifier sends nothing anywhere."""

    code = "notifications_paused"
    message = "Notifications are paused; nothing was sent."


class NotificationsSwitch(KillSwitch):
    """`notifications_paused`, from `NOTIFICATIONS_PAUSED` and the database."""

    on_event = "notifications_paused_on"
    off_event = "notifications_paused_off"
    request_paused_event = "notify_request_paused"
    error = NotificationsPausedError


class NotifierKillSwitch(KillSwitch):
    """The switch the notifier's clients check before each request (logins too):
    `notifications_paused`, then the CMS kill switch (the portal client checks
    its own switch as well)."""

    def __init__(self, notifications: KillSwitch, cms: KillSwitch) -> None:
        super().__init__()
        self._notifications = notifications
        self._cms = cms

    def paused(self) -> bool:
        return self._notifications.paused() or self._cms.paused()

    def check(self, method: str, path: str) -> None:
        self._notifications.check(method, path)
        self._cms.check(method, path)


def command_handler(
    bot: BotCommands, queue: SendQueue, now: Callable[[], datetime] = utc_now
) -> UpdateHandler:
    """Answers each message to the bot (T115): the commands run in a thread (they
    use the database) and their replies go through the send queue as plain text."""

    async def handle(update: TelegramUpdate) -> None:
        message = BotUpdate(
            update.chat_id, update.chat_type, update.text, update.from_name or None
        )
        replies = await asyncio.to_thread(bot.handle, message, now())
        for reply in replies:
            queue.put(OutgoingMessage(reply.chat_id, reply.text, COMMAND_CATEGORY))

    return handle


def blocked_handler(bot: BotCommands) -> Callable[[int], Awaitable[None]]:
    """The send queue's 403 hook: the student blocked the bot, so the chat is
    unlinked and the copy deleted (T115, as `/unlink`)."""

    async def blocked(chat_id: int) -> None:
        await asyncio.to_thread(bot.chat_blocked, chat_id)

    return blocked


class ExpiryWarnings:
    """Queues the connection-expiry warnings due (T115, P13 R34). Each is recorded
    in the sent log only once Telegram accepted it, so one dropped is queued again
    by a later run; one still in the queue isn't (the queue refuses its key)."""

    category = EXPIRY_CATEGORY
    queued_event = "notify_expiry_warnings_queued"

    def __init__(
        self,
        engine: Engine,
        hasher: NotifyHasher,
        queue: SendQueue,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._engine = engine
        self._hasher = hasher
        self._queue = queue
        self._now = now

    def due(self, now: datetime) -> list[DueWarning]:
        return due_expiry_warnings(self._engine, self._hasher, now)

    async def run_once(self) -> int:
        """Queue the messages due now; returns how many were queued."""
        due = await asyncio.to_thread(self.due, self._now())
        queued = 0
        for warning in due:
            message = OutgoingMessage(
                warning.chat_id,
                warning.text,
                self.category,
                (warning.event_key,),
                on_sent=self._recorder(warning),
            )
            if self._queue.put(message):
                queued += 1
        if queued:
            logger.info(self.queued_event, extra={"count": queued})
        return queued

    def _recorder(self, warning: DueWarning) -> Callable[[], Awaitable[None]]:
        def write() -> None:
            with self._engine.begin() as connection:
                record_sent(connection, warning.user_id, warning.event_key, self._now())

        async def record() -> None:
            await asyncio.to_thread(write)

        return record


class PasswordAlerts(ExpiryWarnings):
    """Queues the level 1 alerts due (T122, P13 R22, R23), like `ExpiryWarnings`:
    one per stop, rebuilt from `notify_state` (`notify.auth_alert`), so a 401 in
    `web` is alerted too and one held by quiet hours goes out after them."""

    category = PASSWORD_STOPPED_CATEGORY
    queued_event = "notify_password_alerts_queued"

    def due(self, now: datetime) -> list[DueWarning]:
        return due_password_alerts(self._engine, self._hasher, now)


class BackOnMessages(ExpiryWarnings):
    """Queues "✅ Notifications are back on." after a re-arm (T123, F12)."""

    category = BACK_ON_CATEGORY
    queued_event = "notify_back_on_queued"

    def due(self, now: datetime) -> list[DueWarning]:
        return due_back_on(self._engine, self._hasher, now)


class PasswordExpiryWarnings(ExpiryWarnings):
    """Queues the level 2 warnings due, 7, 3 and 1 days before the estimated
    expiry (T123, P13 R26), once each per estimate."""

    category = PASSWORD_EXPIRY_CATEGORY
    queued_event = "notify_password_warnings_queued"

    def __init__(
        self,
        engine: Engine,
        hasher: NotifyHasher,
        queue: SendQueue,
        cycle: PasswordCycle,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        super().__init__(engine, hasher, queue, now)
        self._cycle = cycle

    def due(self, now: datetime) -> list[DueWarning]:
        return due_password_warnings(self._engine, self._hasher, self._cycle, now)


def registered_checks() -> dict[str, Check]:
    """The categories' checks; T118-T121 add theirs here. A category with no
    check stays scheduled and isn't run."""
    checks: dict[str, Check] = {Category.CMS_CONTENT: CmsFeedCheck()}
    checks[Category.ANNOUNCEMENT_CHANGES] = AnnouncementChangesCheck()  # T119
    checks.update(grade_checks())
    checks.update(attendance_and_seat_checks())  # T120
    return checks


@dataclass
class Switches:
    notifications: KillSwitch
    cms: KillSwitch
    portal: PortalKillSwitch
    client: KillSwitch = field(init=False)

    def __post_init__(self) -> None:
        self.client = NotifierKillSwitch(self.notifications, self.cms)

    @classmethod
    def from_settings(cls, settings: NotifierSettings) -> "Switches":
        engine = create_engine(
            settings.database, connect_timeout=CONNECT_TIMEOUT_SECONDS
        )
        return cls(
            notifications=NotificationsSwitch(
                lambda: read_flag(engine, NOTIFICATIONS_PAUSED),
                forced=settings.notifications_paused,
            ),
            cms=KillSwitch(
                lambda: read_cms_paused(engine), forced=settings.database.cms_paused
            ),
            portal=PortalKillSwitch(
                lambda: read_portal_paused(engine),
                forced=settings.database.portal_paused,
            ),
        )


class CachedFlag:
    """A switch's state for the event loop: refreshed in a thread every second, so
    reading it never blocks the loop on the database."""

    def __init__(self, read: Callable[[], bool]) -> None:
        self._read = read
        self.value = False

    async def refresh(self) -> None:
        self.value = await asyncio.to_thread(self._read)

    def __call__(self) -> bool:
        return self.value


def budgets(settings: NotifierSettings, engine: Engine) -> dict[str, Budget]:
    rates = settings.rate_budget
    return {
        CMS_HOST: SharedRateBudget(
            engine,
            upstream=Upstream.CMS,
            per_second=rates.cms_rps,
            background_per_second=rates.notify_cms_rps,
        ),
        PORTAL_HOST: SharedRateBudget(
            engine,
            upstream=Upstream.PORTAL,
            per_second=rates.portal_rps,
            background_per_second=rates.notify_portal_rps,
        ),
    }


def client_factories(
    settings: NotifierSettings, switches: Switches, host_budgets: Mapping[str, Budget]
) -> tuple[
    Callable[[CmsCredentials], CmsClient], Callable[[CmsCredentials], PortalClient]
]:
    """New clients per round, each with its own transport: an NTLM login belongs
    to its connections, so they are never shared between students."""

    def cms(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(
            credentials.username,
            credentials.nt_hash,
            transport=NotifierTransport(host_budgets),
            kill_switch=switches.client,
        )

    def portal(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=NotifierTransport(host_budgets),
            kill_switch=switches.client,
            portal_kill_switch=switches.portal,
            user_agent=settings.portal_user_agent,
        )

    return cms, portal


def prepare_keys(engine: Engine, keys: NotifierKeys) -> None:
    """Check the deployed key and re-wrap old copies, one instance at a time."""
    with engine.connect() as connection:
        key = func.hashtextextended(STARTUP_LOCK, 0)
        connection.execute(select(func.pg_advisory_lock(key)))
        connection.commit()
        try:
            check_deployed_key(keys.unwrapper, keys.current)
            rewrap_copies(engine, keys.unwrapper, keys.current)
        finally:
            connection.execute(select(func.pg_advisory_unlock(key)))
            connection.commit()


async def _every(
    interval: float, stop: asyncio.Event, job: Callable[[], Awaitable[object]]
) -> None:
    while not stop.is_set():
        try:
            await job()
        except Exception as exc:  # noqa: BLE001 - retried next interval
            logger.warning(
                "notify_periodic_failed", extra={"error": type(exc).__name__}
            )
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), interval)


class BudgetReport:
    """Logs `notify_budget` per upstream every `BUDGET_REPORT_INTERVAL` (T126):
    the background slots this process took, waited for and gave up on since the
    last line. It is also the notifier's heartbeat: the "notifier down" alert fires
    when no line arrives for 10 minutes (operations.md#notifier-alerts)."""

    def __init__(
        self,
        host_budgets: Mapping[str, Budget],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._budgets = [
            budget
            for budget in host_budgets.values()
            if isinstance(budget, SharedRateBudget)
        ]
        self._clock = clock
        self._since = clock()

    def log(self) -> None:
        now = self._clock()
        window, self._since = now - self._since, now
        for budget in self._budgets:
            stats = budget.take_background_stats()
            logger.info(
                "notify_budget",
                extra={
                    "upstream": budget.upstream,
                    "slots": stats.slots,
                    "waited": stats.waited,
                    "busy": stats.busy,
                    "background_rps": budget.background_per_second,
                    "window_seconds": round(window, 1),
                },
            )


async def serve(
    settings: NotifierSettings,
    keys: NotifierKeys,
    engine: Engine,
    *,
    api: TelegramApi,
    poll_api: TelegramApi,
    switches: Switches,
    host_budgets: Mapping[str, Budget],
    stop: asyncio.Event,
    checks: Mapping[str, Check] | None = None,
) -> None:
    """Run the notifier until `stop` is set."""
    notifications = CachedFlag(switches.notifications.paused)
    cms_paused = CachedFlag(switches.cms.paused)
    portal_paused = CachedFlag(switches.portal.paused)

    async def telegram_send(chat_id: int, text: str, entities: Entities) -> None:
        await asyncio.to_thread(api.send_message, chat_id, text, entities)

    bot = BotCommands(engine, site_url=settings.site_url)
    queue = SendQueue(
        telegram_send, chat_blocked=blocked_handler(bot), paused=notifications
    )

    cms_client, portal_client = client_factories(settings, switches, host_budgets)
    cadences = dict(settings.cadences)
    ctx = RoundContext(
        engine=engine,
        hasher=NotifyHasher(settings.hmac_key),
        unwrapper=keys.unwrapper,
        queue=queue,
        checks=registered_checks() if checks is None else checks,
        cadences=cadences,
        fast_quiet=settings.fast_quiet,
        cms_client=cms_client,
        portal_client=portal_client,
    )
    handle = command_handler(bot, queue, ctx.now)
    expiry = ExpiryWarnings(engine, ctx.hasher, queue, ctx.now)
    password_alerts = PasswordAlerts(engine, ctx.hasher, queue, ctx.now)
    back_on = BackOnMessages(engine, ctx.hasher, queue, ctx.now)
    password_warnings = PasswordExpiryWarnings(
        engine, ctx.hasher, queue, settings.password_cycle, ctx.now
    )
    scheduler = Scheduler(
        ctx,
        notifications_paused=notifications,
        cms_paused=cms_paused,
        portal_paused=portal_paused,
    )

    async def refresh_switches() -> None:
        await asyncio.gather(
            notifications.refresh(), cms_paused.refresh(), portal_paused.refresh()
        )

    async def webhook() -> None:
        await asyncio.to_thread(check_webhook, api)

    async def expiry_warnings() -> None:
        if not notifications():
            await expiry.run_once()

    async def course_grades_cadence() -> None:
        await adjust_course_grades_cadence(engine, cadences, settings.cadences)

    async def password_stopped() -> None:
        if not notifications():
            await password_alerts.run_once()
            await back_on.run_once()
            await password_warnings.run_once()

    report = BudgetReport(host_budgets)

    async def budget_report() -> None:
        report.log()

    await refresh_switches()
    loops = [
        asyncio.create_task(_every(1.0, stop, refresh_switches)),
        asyncio.create_task(_every(PERIODIC_INTERVAL.total_seconds(), stop, webhook)),
        asyncio.create_task(
            _every(PERIODIC_INTERVAL.total_seconds(), stop, expiry_warnings)
        ),
        asyncio.create_task(
            _every(PERIODIC_INTERVAL.total_seconds(), stop, course_grades_cadence)
        ),
        asyncio.create_task(
            _every(PASSWORD_ALERT_INTERVAL.total_seconds(), stop, password_stopped)
        ),
        asyncio.create_task(
            _every(BUDGET_REPORT_INTERVAL.total_seconds(), stop, budget_report)
        ),
        asyncio.create_task(queue.run(stop)),
        asyncio.create_task(scheduler.run(stop)),
    ]
    # The long poll holds a request open for up to 30 seconds: cancelled on stop
    # rather than waited for. Unconfirmed updates come again on the next start.
    poll = asyncio.create_task(poll_updates(poll_api, handle, stop))
    try:
        await stop.wait()
    finally:
        stop.set()
        poll.cancel()
        await asyncio.gather(poll, *loops, return_exceptions=True)


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu notifier`: runs until SIGTERM or SIGINT."""
    env = os.environ if environ is None else environ
    try:
        settings = load_notifier_settings(env)
        keys = load_notifier_keys(env)
    except ConfigError as exc:
        print(f"mcp-giu notifier: {exc}", file=sys.stderr)
        return 1
    configure_logging("notifier")
    engine = create_engine(settings.database)
    try:
        prepare_keys(engine, keys)
    except ConfigError as exc:
        logger.error("notify_key_check_failed")
        print(f"mcp-giu notifier: {exc}", file=sys.stderr)
        engine.dispose()
        return 1
    switches = Switches.from_settings(settings)
    for switch in (switches.notifications, switches.cms, switches.portal):
        if switch.forced:
            switch.announce_forced()
    budget_engine = create_budget_engine(settings.database)
    api = TelegramApi(settings.bot_token)
    poll_api = TelegramApi(settings.bot_token)

    async def run() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(signum, stop.set)
            except NotImplementedError:  # Windows: dev only
                signal.signal(signum, lambda *_: loop.call_soon_threadsafe(stop.set))
        await serve(
            settings,
            keys,
            engine,
            api=api,
            poll_api=poll_api,
            switches=switches,
            host_budgets=budgets(settings, budget_engine),
            stop=stop,
        )

    logger.info("notifier_started")
    try:
        asyncio.run(run())
    finally:
        api.close()
        poll_api.close()
        budget_engine.dispose()
        engine.dispose()
    logger.info("notifier_stopped")
    return 0
