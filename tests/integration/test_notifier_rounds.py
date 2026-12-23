"""The notifier's scheduler and rounds (T117) against the Postgres named by
DATABASE_URL and the fake CMS and portal: due checks, sending once, the switches,
two instances, the faster exam-seat cadence, quiet hours and the 401 stop."""

import asyncio
import random
import secrets
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from html import escape
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from bs4 import BeautifulSoup
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms, Page
from fake_portal import SCHEDULE_PATH, FakePortal
from sqlalchemy import Engine, delete, insert, select, text

from giu_cms_mcp.announcement_diff import diff_announcements
from giu_cms_mcp.auth.login_guard import LoginGuard
from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    seal_copy,
    write_pending_copy,
)
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import md4
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.announcement_changes import AnnouncementChangesCheck
from giu_cms_mcp.notify.auth_alert import due_password_alerts
from giu_cms_mcp.notify.checks import Check, Item, Sessions
from giu_cms_mcp.notify.cms_feed import CmsFeedCheck
from giu_cms_mcp.notify.copy_key import LocalKeyUnwrapper
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import (
    FULL_ANNOUNCEMENT,
    Line,
    announcement_changed,
    summary,
)
from giu_cms_mcp.notify.round import RoundContext, RoundLock, RoundOutcome, run_round
from giu_cms_mcp.notify.scheduler import Scheduler
from giu_cms_mcp.notify.service import NotificationsSwitch, NotifierKillSwitch
from giu_cms_mcp.notify.settings import DEFAULT_CADENCES
from giu_cms_mcp.notify.telegram import Entities, SendQueue, TelegramRejected
from giu_cms_mcp.parsers.announcements import history_markdown
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.parsers.notification import NOTIFICATION_PATH
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.portal.client import PortalAuthError, PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.store.announcements import AnnouncementHistory
from giu_cms_mcp.store.notifications import (
    Category,
    NotificationSettings,
    NotifyState,
    RunResult,
    Upstream,
    claim_due_checks,
    get_auth_health,
    get_fingerprints,
    get_seen_notification_id,
    link_chat,
    load_copy,
    notify_schedule,
    save_notification_settings,
    schedule_check,
    set_notify_state,
)
from giu_cms_mcp.store.settings import NOTIFICATIONS_PAUSED, NOTIFY_FAST, settings
from giu_cms_mcp.store.vault import users

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

EXAM_SEATS = Category.EXAM_SEATS
MIDTERMS = Category.MIDTERMS
TRANSCRIPT = Category.TRANSCRIPT
ATTENDANCE = Category.ATTENDANCE_WARNINGS

T0 = datetime(2026, 9, 1, 9, tzinfo=UTC)
CHAT = 7117
CMS_CATEGORY = EXAM_SEATS
PORTAL_CATEGORY = TRANSCRIPT
CAIRO = ZoneInfo("Africa/Cairo")

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = NotifierPublicKey("v1", KEY.public_key())


@dataclass
class Clock:
    at: datetime = T0

    def __call__(self) -> datetime:
        return self.at

    def advance(self, delta: timedelta) -> None:
        self.at += delta


@dataclass
class FakeCheck:
    """A category whose items the test sets; it logs in and reads one page."""

    category: str
    upstream: Upstream = Upstream.CMS
    items: list[Item] = field(default_factory=list)
    fetches: int = 0

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        self.fetches += 1
        if self.upstream is Upstream.CMS:
            client = await sessions.cms()
            await asyncio.to_thread(client.get, HOME_PATH)
        else:
            await sessions.portal()
        return list(self.items)


def seat(exam: str, room: str = "Hall 1") -> Item:
    return Item(
        key=("Math", exam),
        seen=("2026-09-10", room, "42"),
        message=f"Exam seat: Math {exam} in {room}",
        course="Math",
    )


@dataclass
class Notifier:
    """A `RoundContext` on the fakes, its send queue and what it sent."""

    engine: Engine
    cms: FakeCms
    portal: FakePortal
    clock: Clock = field(default_factory=Clock)
    checks: dict[str, FakeCheck] = field(default_factory=dict)
    sent: list[tuple[int, str]] = field(default_factory=list)
    reject_sends: bool = False
    notifications_paused: bool = False
    portal_paused: bool = False
    ctx: RoundContext = field(init=False)

    def __post_init__(self) -> None:
        self.checks = {
            CMS_CATEGORY: FakeCheck(CMS_CATEGORY),
            PORTAL_CATEGORY: FakeCheck(PORTAL_CATEGORY, Upstream.PORTAL),
        }

        async def send(chat_id: int, message: str, entities: Entities) -> object:
            if self.reject_sends:
                raise TelegramRejected(400)
            self.sent.append((chat_id, message))
            return None

        def cms_client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username,
                credentials.nt_hash,
                transport=self.cms,
                kill_switch=self.client_switch(),
            )

        def portal_client(credentials: CmsCredentials) -> PortalClient:
            return PortalClient(
                credentials.username,
                credentials.nt_hash,
                transport=self.portal,
                kill_switch=self.client_switch(),
                portal_kill_switch=PortalKillSwitch(forced=self.portal_paused),
            )

        checks: dict[str, Check] = dict(self.checks)
        self.ctx = RoundContext(
            engine=self.engine,
            hasher=NotifyHasher(Secret(bytes(32))),
            unwrapper=LocalKeyUnwrapper({"v1": KEY}),
            queue=SendQueue(send, per_chat_interval=0.0),
            checks=checks,
            cadences=DEFAULT_CADENCES,
            fast_quiet=timedelta(days=3),
            cms_client=cms_client,
            portal_client=portal_client,
            now=self.clock,
            rng=random.Random(0),
        )

    def client_switch(self) -> KillSwitch:
        return NotifierKillSwitch(
            NotificationsSwitch(forced=self.notifications_paused), KillSwitch()
        )

    def scheduler(
        self,
        *,
        notifications_paused: bool = False,
        cms_paused: bool = False,
        portal_paused: bool = False,
    ) -> Scheduler:
        return Scheduler(
            self.ctx,
            notifications_paused=lambda: notifications_paused,
            cms_paused=lambda: cms_paused,
            portal_paused=lambda: portal_paused,
        )

    def round(self, user_id: UUID, *categories: str) -> RoundOutcome:
        async def go() -> RoundOutcome:
            outcome = await run_round(self.ctx, user_id, categories)
            await self.ctx.queue.drain()
            return outcome

        return asyncio.run(go())

    def pass_once(
        self, *, notifications_paused: bool = False, cms_paused: bool = False
    ) -> int:
        async def go() -> int:
            scheduler = self.scheduler(
                notifications_paused=notifications_paused,
                cms_paused=cms_paused,
                portal_paused=self.portal_paused,
            )
            rounds = await scheduler.run_once()
            await self.ctx.queue.drain()
            return rounds

        return asyncio.run(go())


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    def clean() -> None:
        with migrated_engine.begin() as connection:
            connection.execute(text("TRUNCATE users CASCADE"))
            connection.execute(
                delete(settings).where(
                    settings.c.key.in_([NOTIFY_FAST, NOTIFICATIONS_PAUSED])
                )
            )

    clean()
    yield migrated_engine
    clean()


@pytest.fixture
def notifier(engine: Engine, fake_cms: FakeCms, fake_portal: FakePortal) -> Notifier:
    return Notifier(engine, fake_cms, fake_portal)


def credentials() -> CmsCredentials:
    nt_hash = md4(FAKE_PASSWORD.encode("utf-16-le")).hex()
    return CmsCredentials(Secret(FAKE_USERNAME), Secret(nt_hash))


def add_student(
    engine: Engine,
    *categories: str,
    chat: int | None = CHAT,
    quiet: tuple[time, time] | None = None,
    due: datetime = T0,
    grade_access: bool = True,
) -> UUID:
    """A student with notifications on, `categories` due at `due`."""
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
                grade_access_at=T0 if grade_access else None,
            )
        )
        assert write_pending_copy(
            connection, user_id, seal_copy(credentials(), user_id, PUBLIC, T0)
        )
        set_notify_state(connection, user_id, NotifyState.ON)
        if chat is not None:
            link_chat(connection, user_id, chat, T0)
        start, end = quiet if quiet is not None else (None, None)
        save_notification_settings(
            connection,
            user_id,
            NotificationSettings(categories, quiet_start=start, quiet_end=end),
            T0,
        )
        for category in categories:
            schedule_check(connection, user_id, category, due)
    return user_id


@dataclass(frozen=True)
class Row:
    next_due_at: datetime
    last_result: str | None


def schedule_row(engine: Engine, user_id: UUID, category: str) -> Row:
    with engine.connect() as connection:
        row = connection.execute(
            select(notify_schedule.c.next_due_at, notify_schedule.c.last_result).where(
                notify_schedule.c.user_id == user_id,
                notify_schedule.c.category == category,
            )
        ).one()
    return Row(row.next_due_at, row.last_result)


def due_in(engine: Engine, user_id: UUID, category: str, now: datetime) -> timedelta:
    return schedule_row(engine, user_id, category).next_due_at - now


# Due checks run; a new item is sent once (AC 1)


def test_due_checks_run_and_a_new_item_is_sent_once(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY)
    check = notifier.checks[CMS_CATEGORY]
    check.items = [seat("Final")]

    # The first check records what is there already and sends nothing.
    assert notifier.pass_once() == 1
    assert check.fetches == 1
    assert notifier.sent == []
    assert schedule_row(notifier.engine, user_id, CMS_CATEGORY).last_result == (
        RunResult.BASELINE
    )
    # Not due again yet: nothing runs.
    assert notifier.pass_once() == 0

    check.items = [seat("Final"), seat("Midterm")]
    notifier.clock.advance(timedelta(hours=2))
    assert notifier.pass_once() == 1
    assert notifier.sent == [(CHAT, "Exam seat: Math Midterm in Hall 1")]
    assert schedule_row(notifier.engine, user_id, CMS_CATEGORY).last_result == (
        RunResult.OK
    )

    notifier.clock.advance(timedelta(hours=2))
    assert notifier.pass_once() == 1
    assert check.fetches == 3
    assert len(notifier.sent) == 1


def test_a_round_logs_in_once_per_system(notifier: Notifier) -> None:
    other = FakeCheck(MIDTERMS)
    notifier.checks[MIDTERMS] = other
    notifier.ctx.checks = dict(notifier.checks)
    user_id = add_student(notifier.engine, CMS_CATEGORY, MIDTERMS, PORTAL_CATEGORY)

    outcome = notifier.round(user_id, CMS_CATEGORY, MIDTERMS, PORTAL_CATEGORY)

    assert outcome.ran
    assert outcome.logins == 2
    assert other.fetches == 1
    assert len(notifier.cms.authenticate_messages()) == 1
    assert len(notifier.portal.authenticate_messages()) == 1
    with notifier.engine.connect() as connection:
        health = get_auth_health(connection, user_id)
    assert health is not None
    assert health.last_auth_ok_at == T0


# The switches stop the notifier within one round (AC 2)


def test_nothing_is_claimed_while_notifications_or_the_cms_are_paused(
    notifier: Notifier,
) -> None:
    add_student(notifier.engine, CMS_CATEGORY, PORTAL_CATEGORY)

    assert notifier.scheduler(notifications_paused=True).claimable() == []
    assert notifier.scheduler(cms_paused=True).claimable() == []
    assert notifier.pass_once(notifications_paused=True) == 0
    assert notifier.pass_once(cms_paused=True) == 0
    assert notifier.cms.requests == []
    assert notifier.portal.requests == []


def test_a_portal_pause_leaves_only_the_cms_categories(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY, PORTAL_CATEGORY)

    assert notifier.scheduler(portal_paused=True).claimable() == [CMS_CATEGORY]
    notifier.portal_paused = True
    assert notifier.pass_once() == 1

    assert notifier.checks[CMS_CATEGORY].fetches == 1
    assert notifier.checks[PORTAL_CATEGORY].fetches == 0
    assert notifier.portal.requests == []
    assert due_in(notifier.engine, user_id, PORTAL_CATEGORY, T0) == timedelta(0)


def test_a_pause_during_a_round_stops_it_before_any_request(
    notifier: Notifier,
) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY, PORTAL_CATEGORY)
    notifier.notifications_paused = True

    outcome = notifier.round(user_id, CMS_CATEGORY, PORTAL_CATEGORY)

    assert outcome.reason == "paused"
    assert notifier.cms.requests == []
    assert notifier.portal.requests == []
    for category in (CMS_CATEGORY, PORTAL_CATEGORY):
        assert due_in(notifier.engine, user_id, category, T0) == timedelta(minutes=5)


def test_a_portal_pause_during_a_round_skips_only_the_portal_checks(
    notifier: Notifier,
) -> None:
    user_id = add_student(notifier.engine, PORTAL_CATEGORY, CMS_CATEGORY)
    notifier.portal_paused = True

    outcome = notifier.round(user_id, PORTAL_CATEGORY, CMS_CATEGORY)

    assert outcome.results == {CMS_CATEGORY: RunResult.BASELINE}
    assert notifier.portal.requests == []
    assert due_in(notifier.engine, user_id, PORTAL_CATEGORY, T0) == timedelta(minutes=5)


# Two instances never check the same student (AC 3)


def test_a_student_another_instance_is_checking_is_left_alone(
    notifier: Notifier,
) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY)
    other = RoundLock(notifier.engine, user_id)
    assert other.acquire()
    try:
        outcome = notifier.round(user_id, CMS_CATEGORY)
    finally:
        other.release()

    assert outcome.reason == "busy"
    assert notifier.checks[CMS_CATEGORY].fetches == 0
    assert due_in(notifier.engine, user_id, CMS_CATEGORY, T0) == timedelta(minutes=1)


def test_concurrent_claims_never_overlap(notifier: Notifier) -> None:
    students = [
        add_student(notifier.engine, CMS_CATEGORY, chat=CHAT + i) for i in range(6)
    ]

    with notifier.engine.connect() as first, notifier.engine.connect() as second:
        mine = claim_due_checks(first, T0, 4)
        theirs = claim_due_checks(second, T0, 10)
        first.rollback()
        second.rollback()

    assert len(mine) == 4
    assert len(theirs) == 2
    assert {c.user_id for c in mine} | {c.user_id for c in theirs} == set(students)


def test_claimed_checks_are_leased(notifier: Notifier) -> None:
    add_student(notifier.engine, CMS_CATEGORY)
    one, two = notifier.scheduler(), notifier.scheduler()

    assert len(one.claim(None)) == 1
    assert two.claim(None) == []
    notifier.clock.advance(timedelta(minutes=16))
    assert len(two.claim(None)) == 1


# A round's login carries the student's other checks due soon on that system


def reschedule(engine: Engine, user_id: UUID, category: str, at: datetime) -> None:
    with engine.begin() as connection:
        schedule_check(connection, user_id, category, at)


def test_checks_due_soon_on_the_same_system_ride_along(notifier: Notifier) -> None:
    for category in (MIDTERMS, ATTENDANCE):
        notifier.checks[category] = FakeCheck(category)
    notifier.ctx.checks = dict(notifier.checks)
    user_id = add_student(
        notifier.engine, CMS_CATEGORY, MIDTERMS, ATTENDANCE, PORTAL_CATEGORY
    )
    # Hourly checks ride along within 15 minutes; the daily portal one within 6
    # hours, but only with a portal login.
    reschedule(notifier.engine, user_id, MIDTERMS, T0 + timedelta(minutes=14))
    reschedule(notifier.engine, user_id, ATTENDANCE, T0 + timedelta(minutes=16))
    reschedule(notifier.engine, user_id, PORTAL_CATEGORY, T0 + timedelta(hours=1))

    assert notifier.pass_once() == 1

    assert notifier.checks[CMS_CATEGORY].fetches == 1
    assert notifier.checks[MIDTERMS].fetches == 1
    assert notifier.checks[ATTENDANCE].fetches == 0
    assert notifier.checks[PORTAL_CATEGORY].fetches == 0
    assert len(notifier.cms.authenticate_messages()) == 1
    assert notifier.portal.requests == []
    assert schedule_row(notifier.engine, user_id, MIDTERMS).last_result == (
        RunResult.BASELINE
    )
    assert due_in(notifier.engine, user_id, ATTENDANCE, T0) == timedelta(minutes=16)


def test_a_portal_check_carries_the_next_portal_check(notifier: Notifier) -> None:
    notifier.checks[MIDTERMS] = FakeCheck(MIDTERMS, Upstream.PORTAL)
    notifier.ctx.checks = dict(notifier.checks)
    user_id = add_student(notifier.engine, MIDTERMS, PORTAL_CATEGORY)
    reschedule(notifier.engine, user_id, PORTAL_CATEGORY, T0 + timedelta(hours=5))

    assert notifier.pass_once() == 1

    assert notifier.checks[MIDTERMS].fetches == 1
    assert notifier.checks[PORTAL_CATEGORY].fetches == 1
    assert len(notifier.portal.authenticate_messages()) == 1


def test_checks_due_soon_are_not_claimed_on_their_own(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY, MIDTERMS)
    notifier.checks[MIDTERMS] = FakeCheck(MIDTERMS)
    notifier.ctx.checks = dict(notifier.checks)
    for category in (CMS_CATEGORY, MIDTERMS):
        reschedule(notifier.engine, user_id, category, T0 + timedelta(minutes=5))

    assert notifier.pass_once() == 0
    assert notifier.cms.requests == []


# The faster exam-seat cadence (AC 4)


def test_a_new_exam_seat_pulls_every_student_in_then_lets_go(
    notifier: Notifier,
) -> None:
    finder = add_student(notifier.engine, EXAM_SEATS)
    other = add_student(
        notifier.engine, EXAM_SEATS, chat=CHAT + 1, due=T0 + timedelta(hours=3)
    )
    check = notifier.checks[EXAM_SEATS]

    notifier.round(finder, EXAM_SEATS)
    assert timedelta(minutes=54) <= due_in(notifier.engine, finder, EXAM_SEATS, T0)

    notifier.clock.advance(timedelta(hours=1))
    now = notifier.clock()
    check.items = [seat("Final")]
    notifier.round(finder, EXAM_SEATS)

    assert len(notifier.sent) == 1
    fast = timedelta(minutes=15)
    assert due_in(notifier.engine, finder, EXAM_SEATS, now) <= fast * 1.1
    assert due_in(notifier.engine, other, EXAM_SEATS, now) == fast

    # Three quiet days later both are back to the hourly check.
    notifier.clock.advance(timedelta(days=3, minutes=1))
    now = notifier.clock()
    notifier.round(finder, EXAM_SEATS)
    notifier.round(other, EXAM_SEATS)
    for user_id in (finder, other):
        assert due_in(notifier.engine, user_id, EXAM_SEATS, now) >= timedelta(
            minutes=54
        )


# Quiet hours; a failed send is found again (AC 5)


def test_a_change_in_quiet_hours_is_sent_after_them(notifier: Notifier) -> None:
    evening = datetime(2026, 9, 1, 21, tzinfo=CAIRO)
    notifier.clock.at = evening
    user_id = add_student(
        notifier.engine, CMS_CATEGORY, quiet=(time(22), time(7)), due=evening
    )
    check = notifier.checks[CMS_CATEGORY]
    assert notifier.pass_once() == 1  # The baseline, before the quiet hours.

    check.items = [seat("Final")]
    notifier.clock.at = datetime(2026, 9, 1, 23, tzinfo=CAIRO)
    schedule_check_at(notifier.engine, user_id, notifier.clock())
    assert notifier.pass_once() == 1

    assert check.fetches == 1
    assert notifier.sent == []
    resume = schedule_row(notifier.engine, user_id, CMS_CATEGORY).next_due_at
    morning = datetime(2026, 9, 2, 7, tzinfo=CAIRO)
    assert morning <= resume <= morning + timedelta(minutes=10)

    notifier.clock.at = morning + timedelta(minutes=11)
    assert notifier.pass_once() == 1
    assert notifier.sent == [(CHAT, "Exam seat: Math Final in Hall 1")]


def schedule_check_at(engine: Engine, user_id: UUID, at: datetime) -> None:
    with engine.begin() as connection:
        schedule_check(connection, user_id, CMS_CATEGORY, at)


def test_a_failed_send_is_found_again_by_the_next_check(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY)
    check = notifier.checks[CMS_CATEGORY]
    notifier.round(user_id, CMS_CATEGORY)

    check.items = [seat("Final")]
    notifier.reject_sends = True
    notifier.round(user_id, CMS_CATEGORY)
    assert notifier.sent == []
    assert notifier.ctx.queue.dropped == 1

    notifier.reject_sends = False
    notifier.round(user_id, CMS_CATEGORY)
    assert notifier.sent == [(CHAT, "Exam seat: Math Final in Hall 1")]

    notifier.round(user_id, CMS_CATEGORY)
    assert len(notifier.sent) == 1


# The 401 stop and the rounds that fetch nothing


def test_a_cms_401_stops_the_student_before_any_portal_login(
    engine: Engine, fake_portal: FakePortal
) -> None:
    wrong = FakeCms(md4(b"something else"))
    notifier = Notifier(engine, wrong, fake_portal)
    user_id = add_student(engine, CMS_CATEGORY, PORTAL_CATEGORY)

    outcome = notifier.round(user_id, CMS_CATEGORY, PORTAL_CATEGORY)

    assert outcome.reason == "auth_stopped"
    assert outcome.logins == 1
    assert len(wrong.authenticate_messages()) == 1
    assert fake_portal.requests == []
    with engine.connect() as connection:
        health = get_auth_health(connection, user_id)
        assert load_copy(connection, user_id) is None
    assert health is not None
    assert health.notify_state is NotifyState.AUTH_STOPPED
    assert health.cms_auth_failed_at == T0
    assert health.portal_auth_failed_at == T0
    for category in (CMS_CATEGORY, PORTAL_CATEGORY):
        assert schedule_row(engine, user_id, category).last_result == RunResult.ERROR
    # Not on any more: never claimed again.
    notifier.clock.advance(timedelta(days=1))
    assert notifier.pass_once() == 0
    assert alerted(notifier) == [user_id]
    # Nor does `web` try the password again, on either system.
    pool = web_pool(engine, wrong, fake_portal)

    async def web() -> None:
        with pytest.raises(CmsAuthError):
            await pool.get(str(user_id), HOME_PATH)
        with pytest.raises(CmsAuthError):
            await pool.portal_get(str(user_id), SCHEDULE_PATH)

    asyncio.run(web())

    assert len(wrong.authenticate_messages()) == 1
    assert fake_portal.authenticate_messages() == []


# One failed attempt per system, in either process (T122)


class WebSource:
    """`web`'s credential source for the student of `credentials()`."""

    async def credentials(self, user_id: str) -> CmsCredentials:
        return credentials()

    async def mark_invalid(self, user_id: str) -> None:
        pass


def web_pool(engine: Engine, cms: FakeCms, portal: FakePortal) -> SessionPool:
    """`web`'s session pool on the fakes, guarded as `web.app` wires it."""

    def portal_client(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=portal,
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    return SessionPool(
        WebSource(),
        client_factory=lambda c: CmsClient(c.username, c.nt_hash, transport=cms),
        portal_client_factory=portal_client,
        login_guard=lambda user_id, upstream: LoginGuard(
            engine, UUID(user_id), Upstream(upstream), now=lambda: T0
        ),
    )


def alerted(notifier: Notifier) -> list[UUID]:
    due = due_password_alerts(notifier.engine, notifier.ctx.hasher, T0)
    return [alert.user_id for alert in due]


def test_a_portal_401_stops_the_student_and_web_does_not_try_it_again(
    engine: Engine, fake_cms: FakeCms
) -> None:
    wrong = FakePortal(md4(b"something else"))
    notifier = Notifier(engine, fake_cms, wrong)
    user_id = add_student(engine, CMS_CATEGORY, PORTAL_CATEGORY)

    outcome = notifier.round(user_id, CMS_CATEGORY, PORTAL_CATEGORY)

    assert outcome.reason == "auth_stopped"
    assert outcome.logins == 2
    assert len(wrong.authenticate_messages()) == 1
    with engine.connect() as connection:
        health = get_auth_health(connection, user_id)
        assert load_copy(connection, user_id) is None
    assert health is not None
    assert health.notify_state is NotifyState.AUTH_STOPPED
    assert health.cms_auth_failed_at is None
    assert health.portal_auth_failed_at == T0
    assert health.last_auth_ok_at == T0
    assert alerted(notifier) == [user_id]

    pool = web_pool(engine, fake_cms, wrong)
    # `web` logs in to the CMS on its own connection.
    fake_cms.authenticated = False

    async def web() -> None:
        with pytest.raises(PortalAuthError):
            await pool.portal_get(str(user_id), SCHEDULE_PATH)
        # The CMS didn't refuse: it still works.
        (await pool.get(str(user_id), HOME_PATH)).close()

    asyncio.run(web())

    assert len(wrong.authenticate_messages()) == 1
    assert len(fake_cms.authenticate_messages()) == 2


def test_a_401_in_web_stops_the_notifications_the_same_way(
    engine: Engine, fake_portal: FakePortal
) -> None:
    wrong = FakeCms(md4(b"something else"))
    notifier = Notifier(engine, wrong, fake_portal)
    user_id = add_student(engine, CMS_CATEGORY, PORTAL_CATEGORY)
    pool = web_pool(engine, wrong, fake_portal)

    async def web() -> None:
        with pytest.raises(CmsAuthError):
            await pool.get(str(user_id), HOME_PATH)
        with pytest.raises(CmsAuthError):
            await pool.portal_get(str(user_id), SCHEDULE_PATH)
        # Another `web` instance (or this one after a restart) doesn't try either.
        other = web_pool(engine, wrong, fake_portal)
        with pytest.raises(PortalAuthError):
            await other.portal_get(str(user_id), SCHEDULE_PATH)
        with pytest.raises(CmsAuthError):
            await other.get(str(user_id), HOME_PATH)

    asyncio.run(web())

    assert len(wrong.authenticate_messages()) == 1
    assert fake_portal.authenticate_messages() == []
    with engine.connect() as connection:
        health = get_auth_health(connection, user_id)
        assert load_copy(connection, user_id) is None
    assert health is not None
    assert health.notify_state is NotifyState.AUTH_STOPPED
    assert health.cms_auth_failed_at == T0
    assert health.portal_auth_failed_at == T0
    assert alerted(notifier) == [user_id]
    # The notifier never logs in for the student again.
    assert notifier.pass_once() == 0
    outcome = notifier.round(user_id, CMS_CATEGORY, PORTAL_CATEGORY)
    assert outcome.logins == 0
    assert len(wrong.authenticate_messages()) == 1


def wait_for_another_login(engine: Engine) -> None:
    """Returns once another login waits for the student's login lock."""
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with engine.connect() as connection:
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_locks"
                    " WHERE locktype = 'advisory' AND NOT granted"
                )
            ).scalar_one()
        if waiting:
            return
        sleep(0.02)


def refuse_slowly(
    monkeypatch: pytest.MonkeyPatch, fake: FakeCms, engine: Engine
) -> None:
    """The first login's 401 comes only once the other process is trying to log in
    too, so the two logins start at the same moment."""
    verify = fake._verify

    def slow(token: bytes) -> bool:
        wait_for_another_login(engine)
        return verify(token)

    monkeypatch.setattr(fake, "_verify", slow)


def test_web_and_the_notifier_at_once_make_one_cms_attempt(
    engine: Engine, fake_portal: FakePortal, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrong = FakeCms(md4(b"something else"))
    refuse_slowly(monkeypatch, wrong, engine)
    notifier = Notifier(engine, wrong, fake_portal)
    user_id = add_student(engine, CMS_CATEGORY, PORTAL_CATEGORY)
    pool = web_pool(engine, wrong, fake_portal)

    async def web() -> None:
        with pytest.raises(CmsAuthError):
            await pool.get(str(user_id), HOME_PATH)

    async def both() -> RoundOutcome:
        outcome, _ = await asyncio.gather(
            run_round(notifier.ctx, user_id, [CMS_CATEGORY, PORTAL_CATEGORY]), web()
        )
        await notifier.ctx.queue.drain()
        return outcome

    outcome = asyncio.run(both())

    assert outcome.reason == "auth_stopped"
    assert len(wrong.authenticate_messages()) == 1
    assert fake_portal.authenticate_messages() == []
    assert alerted(notifier) == [user_id]


def test_web_and_the_notifier_at_once_make_one_portal_attempt(
    engine: Engine, fake_cms: FakeCms, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrong = FakePortal(md4(b"something else"))
    refuse_slowly(monkeypatch, wrong, engine)
    notifier = Notifier(engine, fake_cms, wrong)
    user_id = add_student(engine, PORTAL_CATEGORY)
    pool = web_pool(engine, fake_cms, wrong)

    async def web() -> None:
        with pytest.raises(PortalAuthError):
            await pool.portal_get(str(user_id), SCHEDULE_PATH)

    async def both() -> RoundOutcome:
        outcome, _ = await asyncio.gather(
            run_round(notifier.ctx, user_id, [PORTAL_CATEGORY]), web()
        )
        await notifier.ctx.queue.drain()
        return outcome

    outcome = asyncio.run(both())

    assert outcome.reason == "auth_stopped"
    assert len(wrong.authenticate_messages()) == 1
    assert fake_cms.authenticate_messages() == []
    assert alerted(notifier) == [user_id]


def test_a_student_with_no_chat_is_not_logged_in(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY, chat=None)

    outcome = notifier.round(user_id, CMS_CATEGORY)

    assert outcome.reason == "no_chat"
    assert notifier.cms.requests == []
    assert schedule_row(notifier.engine, user_id, CMS_CATEGORY).last_result == (
        RunResult.ERROR
    )


def test_a_category_with_no_check_waits_a_cadence_without_a_login(
    notifier: Notifier,
) -> None:
    user_id = add_student(notifier.engine, MIDTERMS)

    outcome = notifier.round(user_id, MIDTERMS)

    assert outcome.reason == "no_checks"
    assert notifier.cms.requests == []
    assert due_in(notifier.engine, user_id, MIDTERMS, T0) == timedelta(hours=1)


def test_a_category_turned_off_is_unscheduled(notifier: Notifier) -> None:
    user_id = add_student(notifier.engine, CMS_CATEGORY)
    with notifier.engine.begin() as connection:
        schedule_check(connection, user_id, PORTAL_CATEGORY, T0)

    notifier.round(user_id, CMS_CATEGORY, PORTAL_CATEGORY)

    assert notifier.checks[PORTAL_CATEGORY].fetches == 0
    with notifier.engine.connect() as connection:
        categories = connection.execute(
            select(notify_schedule.c.category).where(
                notify_schedule.c.user_id == user_id
            )
        ).scalars()
        assert set(categories) == {CMS_CATEGORY}


# The CMS feed check (T118): one message per new feed row, never twice, nothing
# on the first check, and only the feed page is read.

FEED = Category.CMS_CONTENT
_NORMAL_FEED = (
    Path(__file__).parents[1] / "fixtures" / "cms" / "notifications" / "normal.html"
).read_text(encoding="utf-8")
_FEED_HEAD = _NORMAL_FEED[: _NORMAL_FEED.index("<tr>", _NORMAL_FEED.index("</th>"))]
_FEED_TAIL = _NORMAL_FEED[_NORMAL_FEED.index("</table>") :]
_FEED_COURSES = {
    "CSEN 401": "(|CSEN 401|) Example Programming Lab (2617)",
    "MATH 000": "(|MATH 000|) Example Mathematics (2618)",
}
LAB = "Example Programming Lab (CSEN 401)"


def feed_row(
    notification_id: int, title: str, kind: str, details: str, code: str
) -> str:
    cells = [
        "",
        title,
        kind,
        details,
        "12/20/2026 9:00:00 AM",
        "dr.example",
        _FEED_COURSES[code],
        "70",
        str(notification_id),
    ]
    return "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>\n"


def new_content(notification_id: int, name: str, code: str = "CSEN 401") -> str:
    details = f"New content has been added to course: '{_FEED_COURSES[code]}'"
    return feed_row(notification_id, name, "Content", details, code)


def announcement_update(notification_id: int, code: str = "MATH 000") -> str:
    details = f"Announcement was updated in course: '{_FEED_COURSES[code]}'"
    return feed_row(
        notification_id, "Update: Announcement", "Announcement", details, code
    )


def serve_feed(cms: FakeCms, *rows: str) -> None:
    """The feed page with these rows, newest first as the CMS lists them."""
    cms.pages[NOTIFICATIONS_PATH] = Page(body=_FEED_HEAD + "".join(rows) + _FEED_TAIL)


@pytest.fixture
def feed_notifier(notifier: Notifier) -> Notifier:
    notifier.ctx.checks = {FEED: CmsFeedCheck()}
    return notifier


def stored_feed_id(engine: Engine, user_id: UUID) -> int | None:
    with engine.connect() as connection:
        return get_seen_notification_id(connection, user_id)


def feed_fingerprints(engine: Engine, user_id: UUID) -> int:
    with engine.connect() as connection:
        return len(get_fingerprints(connection, user_id, FEED))


OLD_FEED = [new_content(102, "Lecture 1 slides"), new_content(101, "Syllabus")]


def test_a_new_feed_row_is_sent_once_and_the_first_check_sends_nothing(
    feed_notifier: Notifier,
) -> None:
    notifier = feed_notifier
    user_id = add_student(notifier.engine, FEED)
    serve_feed(notifier.cms, *OLD_FEED)

    # The first check stores the highest notificationId and sends nothing.
    assert notifier.round(user_id, FEED).results == {FEED: RunResult.BASELINE}
    assert notifier.sent == []
    assert stored_feed_id(notifier.engine, user_id) == 102

    serve_feed(notifier.cms, new_content(103, "Lab 6 manual"), *OLD_FEED)
    assert notifier.round(user_id, FEED).results == {FEED: RunResult.OK}
    assert notifier.sent == [(CHAT, f"📢 New content\n📚 {LAB}\n📄 Lab 6 manual")]

    # The same row never sends twice: its fingerprint, then the stored ID, which
    # the next check moves past it (only the baseline mark stays).
    notifier.round(user_id, FEED)
    assert stored_feed_id(notifier.engine, user_id) == 103
    assert feed_fingerprints(notifier.engine, user_id) == 1
    notifier.round(user_id, FEED)
    assert len(notifier.sent) == 1

    # The login, then only the feed page: never a notification's detail page.
    pages = [
        urlsplit(request.url).path
        for request in notifier.cms.requests
        if request.ntlm_message_type is None
    ]
    assert set(pages) <= {NOTIFICATIONS_PATH, "/", HOME_PATH}
    assert pages.count(NOTIFICATIONS_PATH) == 4
    assert not [r for r in notifier.cms.requests if NOTIFICATION_PATH in r.url]


def test_old_feed_rows_and_announcement_updates_are_not_news(
    feed_notifier: Notifier,
) -> None:
    notifier = feed_notifier
    user_id = add_student(notifier.engine, FEED)
    serve_feed(notifier.cms, *OLD_FEED)
    notifier.round(user_id, FEED)

    # A row below the stored ID slides into the feed's window, and an edited
    # announcement (T119's) appears above it.
    serve_feed(
        notifier.cms,
        announcement_update(104),
        *OLD_FEED,
        new_content(90, "Old handout"),
    )
    assert notifier.round(user_id, FEED).results == {FEED: RunResult.OK}
    assert notifier.sent == []
    assert stored_feed_id(notifier.engine, user_id) == 102


def test_a_feed_row_whose_send_failed_is_sent_by_the_next_check(
    feed_notifier: Notifier,
) -> None:
    notifier = feed_notifier
    user_id = add_student(notifier.engine, FEED)
    serve_feed(notifier.cms, *OLD_FEED)
    notifier.round(user_id, FEED)

    serve_feed(notifier.cms, new_content(103, "Lab 6 manual"), *OLD_FEED)
    notifier.reject_sends = True
    notifier.round(user_id, FEED)
    assert notifier.sent == []
    notifier.round(user_id, FEED)
    assert stored_feed_id(notifier.engine, user_id) == 102

    # A newer row arrives too: both are sent, then the stored ID covers both.
    notifier.reject_sends = False
    serve_feed(
        notifier.cms,
        new_content(104, "Lab 7 manual"),
        new_content(103, "Lab 6 manual"),
    )
    notifier.round(user_id, FEED)
    assert sorted(notifier.sent) == [
        (CHAT, f"📢 New content\n📚 {LAB}\n📄 Lab 6 manual"),
        (CHAT, f"📢 New content\n📚 {LAB}\n📄 Lab 7 manual"),
    ]
    notifier.round(user_id, FEED)
    assert len(notifier.sent) == 2
    assert stored_feed_id(notifier.engine, user_id) == 104
    assert feed_fingerprints(notifier.engine, user_id) == 1


def test_many_new_feed_rows_send_one_summary(feed_notifier: Notifier) -> None:
    notifier = feed_notifier
    user_id = add_student(notifier.engine, FEED)
    serve_feed(notifier.cms, *OLD_FEED)
    notifier.round(user_id, FEED)

    codes = ["CSEN 401", "MATH 000"] * 3
    rows = [new_content(110 - i, f"Lab {i}", code) for i, code in enumerate(codes)]
    serve_feed(notifier.cms, *rows, *OLD_FEED)
    notifier.round(user_id, FEED)
    maths = "Example Mathematics (MATH 000)"
    lines = [
        Line(LAB if code == "CSEN 401" else maths, f"New content: Lab {i}")
        for i, code in enumerate(codes)
    ]
    assert notifier.sent == [(CHAT, summary(lines))]

    notifier.round(user_id, FEED)
    assert len(notifier.sent) == 1
    assert stored_feed_id(notifier.engine, user_id) == 110


# Edited announcements (T119): one message per course with an "Update:
# Announcement" row, with an excerpt of what changed, and the course page read
# only then.

CHANGES = Category.ANNOUNCEMENT_CHANGES
CSEN = 2617
SEASON = 70
AFTER_THE_EDITS = datetime(2026, 12, 21, 9, tzinfo=UTC)
_CMS_FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms"


def announcements_html(name: str) -> str:
    path = _CMS_FIXTURES / "announcements" / f"{name}.html"
    return path.read_text(encoding="utf-8")


def serve_course_page(cms: FakeCms, announcements: str) -> None:
    """CSEN 401's page (the course page fixture) with this announcements block."""
    html = (_CMS_FIXTURES / "course_page" / "normal.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "lxml")
    block = soup.find(id="ContentPlaceHolderright_ContentPlaceHoldercontent_desc")
    assert block is not None
    block.clear()
    block.append(BeautifulSoup(announcements_html(announcements), "html.parser"))
    cms.pages[course_page_path(CSEN, SEASON)] = Page(body=str(soup))


@pytest.fixture
def changes_notifier(notifier: Notifier) -> Notifier:
    notifier.ctx.checks = {CHANGES: AnnouncementChangesCheck()}
    notifier.clock.at = AFTER_THE_EDITS
    return notifier


def history(notifier: Notifier) -> AnnouncementHistory:
    return AnnouncementHistory(notifier.engine, clock=notifier.clock)


def cms_pages(notifier: Notifier) -> list[str]:
    """The pages requested after logging in, with their query."""
    pages = []
    for request in notifier.cms.requests:
        if request.ntlm_message_type is None:
            url = urlsplit(request.url)
            pages.append(f"{url.path}?{url.query}" if url.query else url.path)
    return pages


def course_page_reads(notifier: Notifier) -> int:
    return cms_pages(notifier).count(course_page_path(CSEN, SEASON))


def test_an_edited_announcement_is_sent_once_with_what_changed(
    changes_notifier: Notifier,
) -> None:
    notifier = changes_notifier
    user_id = add_student(notifier.engine, CHANGES)
    student = str(user_id)
    history(notifier).record(
        student, CSEN, SEASON, history_markdown(announcements_html("normal"))
    )
    serve_feed(notifier.cms, *OLD_FEED)
    serve_course_page(notifier.cms, "edited")

    # The first check is silent; with no update row, no course page is read.
    assert notifier.round(user_id, CHANGES).results == {CHANGES: RunResult.BASELINE}
    assert notifier.round(user_id, CHANGES).results == {CHANGES: RunResult.OK}
    assert notifier.sent == []
    assert course_page_reads(notifier) == 0

    serve_feed(notifier.cms, announcement_update(103, "CSEN 401"), *OLD_FEED)
    assert notifier.round(user_id, CHANGES).results == {CHANGES: RunResult.OK}
    diff = diff_announcements(
        history_markdown(announcements_html("normal")),
        history_markdown(announcements_html("edited")),
    )
    message = announcement_changed(LAB, diff)
    assert notifier.sent == [(CHAT, message)]
    assert message.startswith(f"✏️ Announcement changed\n📚 {LAB}\n\nChanged: Quiz 1")
    assert message.endswith(FULL_ANNOUNCEMENT)
    assert course_page_reads(notifier) == 1

    # Never twice, and the page is not read again for the same row.
    notifier.round(user_id, CHANGES)
    assert len(notifier.sent) == 1
    assert course_page_reads(notifier) == 1

    # The notifier stored the version, so get_announcements shows the change.
    seen = history(notifier).take_changes(student, CSEN, SEASON)
    assert seen is not None
    assert [change.diff for change in seen.changes] == [diff]

    # Only the feed and the course page: never a notification's detail page.
    assert set(cms_pages(notifier)) <= {
        NOTIFICATIONS_PATH,
        course_page_path(CSEN, SEASON),
        "/",
        HOME_PATH,
    }
    assert not [r for r in notifier.cms.requests if NOTIFICATION_PATH in r.url]


def test_an_edit_with_no_earlier_version_names_only_the_course(
    changes_notifier: Notifier,
) -> None:
    notifier = changes_notifier
    user_id = add_student(notifier.engine, CHANGES)
    serve_feed(notifier.cms, announcement_update(103, "CSEN 401"), *OLD_FEED)
    serve_course_page(notifier.cms, "normal")

    # An update row already in the feed is the baseline: no page is read.
    notifier.round(user_id, CHANGES)
    assert course_page_reads(notifier) == 0

    serve_feed(
        notifier.cms,
        announcement_update(105, "CSEN 401"),
        announcement_update(104, "CSEN 401"),
        announcement_update(103, "CSEN 401"),
        *OLD_FEED,
    )
    notifier.round(user_id, CHANGES)
    assert notifier.sent == [(CHAT, f"✏️ Announcement changed\n📚 {LAB}")]
    assert course_page_reads(notifier) == 1
    latest = history(notifier).latest(str(user_id), CSEN, SEASON)
    assert latest is not None
    assert latest.diff is None


def test_a_failed_announcement_send_is_retried_with_its_change(
    changes_notifier: Notifier,
) -> None:
    notifier = changes_notifier
    user_id = add_student(notifier.engine, CHANGES)
    history(notifier).record(
        str(user_id), CSEN, SEASON, history_markdown(announcements_html("normal"))
    )
    serve_feed(notifier.cms, *OLD_FEED)
    notifier.round(user_id, CHANGES)

    serve_feed(notifier.cms, announcement_update(103, "CSEN 401"), *OLD_FEED)
    serve_course_page(notifier.cms, "edited")
    notifier.reject_sends = True
    notifier.round(user_id, CHANGES)
    assert notifier.sent == []

    # The version is stored already; the retry sends its diff all the same.
    notifier.reject_sends = False
    notifier.clock.advance(timedelta(minutes=15))
    notifier.round(user_id, CHANGES)
    assert len(notifier.sent) == 1
    assert "Changed: Quiz 1" in notifier.sent[0][1]
    notifier.round(user_id, CHANGES)
    assert len(notifier.sent) == 1


def test_a_course_page_that_fails_leaves_the_edit_for_the_next_check(
    changes_notifier: Notifier,
) -> None:
    notifier = changes_notifier
    user_id = add_student(notifier.engine, CHANGES)
    serve_feed(notifier.cms, *OLD_FEED)
    notifier.round(user_id, CHANGES)

    # The course page isn't served (404): the check fails and sends nothing.
    serve_feed(notifier.cms, announcement_update(103, "CSEN 401"), *OLD_FEED)
    assert notifier.round(user_id, CHANGES).results == {CHANGES: RunResult.ERROR}
    assert notifier.sent == []

    serve_course_page(notifier.cms, "normal")
    assert notifier.round(user_id, CHANGES).results == {CHANGES: RunResult.OK}
    assert notifier.sent == [(CHAT, f"✏️ Announcement changed\n📚 {LAB}")]
