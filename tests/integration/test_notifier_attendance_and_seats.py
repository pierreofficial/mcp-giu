"""The attendance-warning and exam-seat checks (T120) in real rounds, against the
Postgres named by DATABASE_URL and the fake portal: the first check is silent,
a new warning or a higher level sends one message, a lower level sends nothing,
new and changed seats go as one message, a new seat brings the faster cadence
and a closed page sends nothing."""

import asyncio
import random
import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, Page, redirect
from fake_portal import FakePortal
from sqlalchemy import Engine, delete, insert, select, text
from tool_harness import HTML

from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    seal_copy,
    write_pending_copy,
)
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import md4
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.copy_key import LocalKeyUnwrapper
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.round import RoundContext, run_round
from giu_cms_mcp.notify.service import registered_checks
from giu_cms_mcp.notify.settings import DEFAULT_CADENCES
from giu_cms_mcp.notify.telegram import Entities, SendQueue
from giu_cms_mcp.parsers.attendance_warnings import ATTENDANCE_WARNINGS_PATH
from giu_cms_mcp.parsers.exam_seats import EXAM_SEATS_PATH
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.store.notifications import (
    Category,
    NotificationSettings,
    NotifyState,
    RunResult,
    link_chat,
    notify_schedule,
    save_notification_settings,
    schedule_check,
    set_notify_state,
)
from giu_cms_mcp.store.settings import NOTIFY_FAST, settings
from giu_cms_mcp.store.vault import users

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

ATTENDANCE = Category.ATTENDANCE_WARNINGS
SEATS = Category.EXAM_SEATS
T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
CHAT = 7120
CLOSED = "/WWW/SystemMessage.aspx?err=Exam+seats+are+not+available+yet."
FIXTURES = Path(__file__).parents[1] / "fixtures" / "portal"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

LEVELS = (FIXTURES / "attendance" / "levels.html").read_text(encoding="utf-8")
NO_WARNINGS = (FIXTURES / "attendance" / "none.html").read_text(encoding="utf-8")
SEVERAL = (FIXTURES / "exam_seats" / "several.html").read_text(encoding="utf-8")
NO_SEATS = (FIXTURES / "exam_seats" / "empty.html").read_text(encoding="utf-8")


@dataclass
class Notifier:
    """A `RoundContext` with the registered checks on the fake portal."""

    engine: Engine
    portal: FakePortal
    now: datetime = T0
    sent: list[str] = field(default_factory=list)
    ctx: RoundContext = field(init=False)

    def __post_init__(self) -> None:
        async def send(chat_id: int, message: str, entities: Entities) -> object:
            assert chat_id == CHAT
            self.sent.append(message)
            return None

        def cms_client(credentials: CmsCredentials) -> CmsClient:
            raise AssertionError("these checks read only the portal")

        def portal_client(credentials: CmsCredentials) -> PortalClient:
            return PortalClient(
                credentials.username,
                credentials.nt_hash,
                transport=self.portal,
                kill_switch=KillSwitch(),
                portal_kill_switch=PortalKillSwitch(),
            )

        self.ctx = RoundContext(
            engine=self.engine,
            hasher=NotifyHasher(Secret(bytes(32))),
            unwrapper=LocalKeyUnwrapper({"v1": KEY}),
            queue=SendQueue(send, per_chat_interval=0.0),
            checks=registered_checks(),
            cadences=DEFAULT_CADENCES,
            fast_quiet=timedelta(days=3),
            cms_client=cms_client,
            portal_client=portal_client,
            now=lambda: self.now,
            rng=random.Random(0),
        )

    def show(self, path: str, page: Page | str) -> None:
        self.portal.pages[path] = (
            Page(body=page, headers=HTML) if isinstance(page, str) else page
        )

    def round(self, user_id: UUID, category: str) -> list[str]:
        """Run one round an hour after the last; return what it sent."""
        self.now += timedelta(hours=1)
        before = len(self.sent)

        async def go() -> None:
            await run_round(self.ctx, user_id, (category,))
            await self.ctx.queue.drain()

        asyncio.run(go())
        return self.sent[before:]

    def result(self, user_id: UUID, category: str) -> str | None:
        with self.engine.connect() as connection:
            result: str | None = connection.execute(
                select(notify_schedule.c.last_result).where(
                    notify_schedule.c.user_id == user_id,
                    notify_schedule.c.category == category,
                )
            ).scalar_one()
        return result

    def due_in(self, user_id: UUID, category: str) -> timedelta:
        with self.engine.connect() as connection:
            due: datetime = connection.execute(
                select(notify_schedule.c.next_due_at).where(
                    notify_schedule.c.user_id == user_id,
                    notify_schedule.c.category == category,
                )
            ).scalar_one()
        return due - self.now


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    def clean() -> None:
        with migrated_engine.begin() as connection:
            connection.execute(text("TRUNCATE users CASCADE"))
            connection.execute(delete(settings).where(settings.c.key == NOTIFY_FAST))

    clean()
    yield migrated_engine
    clean()


@pytest.fixture
def notifier(engine: Engine, fake_portal: FakePortal) -> Notifier:
    return Notifier(engine, fake_portal)


def add_student(engine: Engine, *categories: str) -> UUID:
    user_id = uuid4()
    nt_hash = md4(FAKE_PASSWORD.encode("utf-16-le")).hex()
    login = CmsCredentials(Secret(FAKE_USERNAME), Secret(nt_hash))
    public = NotifierPublicKey("v1", KEY.public_key())
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
        assert write_pending_copy(
            connection, user_id, seal_copy(login, user_id, public, T0)
        )
        set_notify_state(connection, user_id, NotifyState.ON)
        link_chat(connection, user_id, CHAT, T0)
        save_notification_settings(
            connection, user_id, NotificationSettings(categories), T0
        )
        for category in categories:
            schedule_check(connection, user_id, category, T0)
    return user_id


def attendance(**levels: int) -> str:
    """The levels fixture with only the courses named (FAKE_101=2, ...) left, at
    the levels given."""
    page = LEVELS
    for code in ("FAKE 101", "FAKE 202", "FAKE 303"):
        row = re.search(
            rf"<tr[^>]*>\s*<td>[^<]*</td><td>{code}</td><td>[^<]*</td><td>\d</td>\s*</tr>",
            page,
        )
        assert row is not None
        level = levels.get(code.replace(" ", "_"))
        kept = (
            "" if level is None else re.sub(r"<td>\d</td>", f"<td>{level}</td>", row[0])
        )
        page = page.replace(row[0], kept)
    return page


def seats(*courses: str, **swaps: str) -> str:
    """The several-seats fixture with only the exams of `courses` left, and each
    `old=new` text of `swaps` swapped."""
    page = SEVERAL
    for row in re.findall(r"<tr>\s*<td>Example [^<]*</td>.*?</tr>", page, re.DOTALL):
        if not any(f"<td>Example {course} " in row for course in courses):
            page = page.replace(row, "")
    for old, new in swaps.items():
        page = page.replace(f"<td>{old.replace('_', ' ')}</td>", f"<td>{new}</td>")
    return page


def test_the_registered_checks_are_the_attendance_and_seat_checks() -> None:
    checks = registered_checks()
    assert checks[ATTENDANCE].category == ATTENDANCE
    assert checks[SEATS].category == SEATS


# Attendance warnings (R11)

AT_LEVEL_3 = "At level 3 the course is dropped. Check with your faculty."


def test_a_new_warning_or_a_higher_level_sends_one_message(notifier: Notifier) -> None:
    student = add_student(notifier.engine, ATTENDANCE)

    # The first check records the warnings already there and sends nothing.
    notifier.show(ATTENDANCE_WARNINGS_PATH, attendance(FAKE_101=1))
    assert notifier.round(student, ATTENDANCE) == []
    assert notifier.result(student, ATTENDANCE) == RunResult.BASELINE

    notifier.show(ATTENDANCE_WARNINGS_PATH, attendance(FAKE_101=2, FAKE_202=1))
    assert notifier.round(student, ATTENDANCE) == [
        f"⚠️ Attendance warning: level 2\n📚 Fake Course One (FAKE 101)\n\n{AT_LEVEL_3}",
        f"⚠️ Attendance warning: level 1\n📚 Fake Lab & Studio (FAKE 202)\n\n{AT_LEVEL_3}",
    ]
    assert notifier.result(student, ATTENDANCE) == RunResult.OK

    # The same page again, and a level going back down, send nothing.
    assert notifier.round(student, ATTENDANCE) == []
    notifier.show(ATTENDANCE_WARNINGS_PATH, attendance(FAKE_101=1, FAKE_202=1))
    assert notifier.round(student, ATTENDANCE) == []

    notifier.show(
        ATTENDANCE_WARNINGS_PATH, attendance(FAKE_101=1, FAKE_202=1, FAKE_303=3)
    )
    assert notifier.round(student, ATTENDANCE) == [
        "⛔ Attendance warning: level 3\n📚 Fake Course Three (FAKE 303)\n\n"
        + "This means the course is dropped. Check with your faculty."
    ]


def test_warnings_that_go_away_send_nothing(notifier: Notifier) -> None:
    student = add_student(notifier.engine, ATTENDANCE)
    notifier.show(ATTENDANCE_WARNINGS_PATH, LEVELS)
    notifier.round(student, ATTENDANCE)

    notifier.show(ATTENDANCE_WARNINGS_PATH, NO_WARNINGS)
    assert notifier.round(student, ATTENDANCE) == []
    assert notifier.result(student, ATTENDANCE) == RunResult.OK


# Exam seats (R12)


def test_new_seats_go_as_one_message_and_bring_the_faster_cadence(
    notifier: Notifier,
) -> None:
    student = add_student(notifier.engine, SEATS)
    notifier.show(EXAM_SEATS_PATH, NO_SEATS)
    assert notifier.round(student, SEATS) == []
    assert timedelta(minutes=54) <= notifier.due_in(student, SEATS)

    notifier.show(EXAM_SEATS_PATH, seats("Networks", "Programming"))
    assert notifier.round(student, SEATS) == [
        "🪑 Exam seats\n\n"
        + "📚 Example Programming\n📝 Midterm\n📅 Mon 21 Dec, 15:00\n"
        + "📍 Exam Hall 3, seat 42\n\n"
        + "📚 Example Networks\n📝 Final\n📅 Wed 23 Dec, 12:30\n📍 Hall B1, seat 17"
    ]
    assert notifier.due_in(student, SEATS) <= timedelta(minutes=15) * 1.1


def test_a_changed_seat_is_marked_changed(notifier: Notifier) -> None:
    student = add_student(notifier.engine, SEATS)
    notifier.show(EXAM_SEATS_PATH, seats("Networks", "Programming"))
    assert notifier.round(student, SEATS) == []

    notifier.show(
        EXAM_SEATS_PATH,
        seats("Networks", "Programming", "German", Hall_B1="Hall B2"),
    )
    assert notifier.round(student, SEATS) == [
        "🪑 Exam seats\n\n"
        + "📚 Example Networks (changed)\n📝 Final\n📅 Wed 23 Dec, 12:30\n"
        + "📍 Hall B2, seat 17\n\n"
        + "📚 Example German & Writing\n📝 Makeup\n📅 Tue 5 Jan, 11:15\n"
        + "📍 Lab C7.02, seat 5"
    ]

    # One exam alone says it changed in its first line; an exam taken off the page sends nothing.
    notifier.show(
        EXAM_SEATS_PATH, seats("Networks", "German", Hall_B1="Hall B2", **{"17": "18"})
    )
    assert notifier.round(student, SEATS) == [
        "🪑 Exam seat changed\n📚 Example Networks\n📝 Final\n"
        + "📅 Wed 23 Dec, 12:30\n📍 Hall B2, seat 18"
    ]


def test_a_closed_page_sends_nothing(notifier: Notifier) -> None:
    student = add_student(notifier.engine, SEATS)
    notifier.show(EXAM_SEATS_PATH, seats("Networks"))
    notifier.round(student, SEATS)

    notifier.show(EXAM_SEATS_PATH, redirect(CLOSED))
    assert notifier.round(student, SEATS) == []
    assert notifier.result(student, SEATS) == RunResult.CLOSED

    # Open again with the same seat: still nothing new.
    notifier.show(EXAM_SEATS_PATH, seats("Networks"))
    assert notifier.round(student, SEATS) == []
