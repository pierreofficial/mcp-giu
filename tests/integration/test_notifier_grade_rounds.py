"""Grade notifications (T121) through real rounds: the three grade checks against
the fake portal and the Postgres named by DATABASE_URL. Each new grade is one
message that only says it's out; no grade value reaches a message or a log."""

import asyncio
import logging
import random
import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from fake_portal import (
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
    FakeStudyYear,
)
from sqlalchemy import Engine, delete, insert, select, text, update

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
from giu_cms_mcp.notify.allow_list import check_notifier_request
from giu_cms_mcp.notify.copy_key import LocalKeyUnwrapper
from giu_cms_mcp.notify.grade_checks import grade_checks
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import BACK_ON
from giu_cms_mcp.notify.round import RoundContext, RoundOutcome, run_round
from giu_cms_mcp.notify.settings import DEFAULT_CADENCES
from giu_cms_mcp.notify.telegram import SendQueue
from giu_cms_mcp.portal.client import PORTAL_BASE_URL, PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.store.notifications import (
    Category,
    NotificationSettings,
    NotifyState,
    RunResult,
    get_fingerprints,
    get_notification_settings,
    link_chat,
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

MIDTERMS = Category.MIDTERMS
TRANSCRIPT = Category.TRANSCRIPT
COURSE_GRADES = Category.COURSE_GRADES
GRADES = (MIDTERMS, TRANSCRIPT, COURSE_GRADES)

T0 = datetime(2026, 9, 1, 9, tzinfo=UTC)
CHAT = 7121
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = NotifierPublicKey("v1", KEY.public_key())

MATH = "4001"
CSEN = "4002"
LOCKED_BY = (
    "You have not evaluated the following staff members, to evaluate these Staff "
    "kindly access the 'Evaluate Staff' item from the Home Page or click here: "
)

# The distinctive values (T121 step 7): none may appear in a message or a log.
DISTINCTIVE = ("17.25", "93%", "93.0", "1.37")


def grade_data() -> FakeDetailData:
    return FakeDetailData(
        grade_courses=[
            FakeGradeCourse(
                MATH,
                "MAT-20300.Mathematics III",
                "17.2500",
                [FakeGradeRow("Quiz", "Quiz 1", "17.25 / 20", "Fake Lecturer One")],
            ),
            FakeGradeCourse(CSEN, "CSE-40100.Computer Programming Lab", None, []),
        ],
        study_years=[
            FakeStudyYear("11", "2024-2025", [("MATH 103 Math I", "A", "6")]),
            FakeStudyYear("12", "2025-2026", [("MATH 203 Math III", "B", "6")], "1.37"),
        ],
        transcript_locked=False,
    )


@dataclass
class Harness:
    """A `RoundContext` with the grade checks on the fake portal, and what it sent."""

    engine: Engine
    portal: FakePortal
    data: FakeDetailData
    at: datetime = T0
    sent: list[str] = field(default_factory=list)
    ctx: RoundContext = field(init=False)

    def __post_init__(self) -> None:
        async def send(chat_id: int, message: str) -> object:
            self.sent.append(message)
            return None

        def cms_client(credentials: CmsCredentials) -> CmsClient:
            raise AssertionError("the grade checks never use the CMS")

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
            checks=grade_checks(),
            cadences=DEFAULT_CADENCES,
            fast_quiet=timedelta(days=3),
            cms_client=cms_client,
            portal_client=portal_client,
            now=lambda: self.at,
            rng=random.Random(0),
        )

    def round(self, user_id: UUID, *categories: str) -> RoundOutcome:
        async def go() -> RoundOutcome:
            outcome = await run_round(self.ctx, user_id, categories)
            await self.ctx.queue.drain()
            return outcome

        self.at += timedelta(hours=1)
        return asyncio.run(go())

    def take(self) -> list[str]:
        sent, self.sent = self.sent, []
        return sent

    def course(self, value: str) -> FakeGradeCourse:
        return next(c for c in self.data.grade_courses if c.value == value)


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
def grades(engine: Engine, fake_cms: FakeCms, fake_portal: FakePortal) -> Harness:
    data = fake_portal.serve_detail_pages(grade_data())
    return Harness(engine, fake_portal, data)


def add_student(
    engine: Engine, *categories: str, chat: int = CHAT, grade_access: bool = True
) -> UUID:
    user_id = uuid4()
    nt_hash = md4(FAKE_PASSWORD.encode("utf-16-le")).hex()
    credentials = CmsCredentials(Secret(FAKE_USERNAME), Secret(nt_hash))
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
            connection, user_id, seal_copy(credentials, user_id, PUBLIC, T0)
        )
        set_notify_state(connection, user_id, NotifyState.ON)
        link_chat(connection, user_id, chat, T0)
        save_notification_settings(
            connection, user_id, NotificationSettings(categories), T0
        )
        for category in categories:
            schedule_check(connection, user_id, category, T0)
    return user_id


def allowed_for_the_notifier(portal: FakePortal) -> None:
    for method, path in portal.methods():
        check_notifier_request(method, PORTAL_BASE_URL + path)


# A new midterm, a transcript change, a new course grade: one message each (AC 1)


def test_a_new_midterm_is_one_message_without_its_value(grades: Harness) -> None:
    user_id = add_student(grades.engine, MIDTERMS)
    assert grades.round(user_id, MIDTERMS).results == {MIDTERMS: RunResult.BASELINE}
    assert grades.take() == []

    grades.course(CSEN).percentage = "93.0000"
    assert grades.round(user_id, MIDTERMS).results == {MIDTERMS: RunResult.OK}
    assert grades.take() == [
        "📝 CSE-40100.Computer Programming Lab: midterm grade is out"
    ]

    # Seen: nothing again. A corrected percentage is news again, still valueless.
    grades.round(user_id, MIDTERMS)
    assert grades.take() == []
    grades.course(CSEN).percentage = "93.5000"
    grades.round(user_id, MIDTERMS)
    assert grades.take() == [
        "📝 CSE-40100.Computer Programming Lab: midterm grade is out"
    ]
    allowed_for_the_notifier(grades.portal)


def test_a_new_course_grade_is_one_message_all_courses_in_one_session(
    grades: Harness,
) -> None:
    user_id = add_student(grades.engine, COURSE_GRADES)
    grades.round(user_id, COURSE_GRADES)
    assert grades.take() == []

    grades.course(CSEN).rows.append(
        FakeGradeRow("Quiz", "Quiz 3", "17.25 / 20", "Fake TA One")
    )
    grades.course(MATH).rows.append(
        FakeGradeRow("Assignment", "Assignment 2 (93%)", "", "Fake TA One")
    )
    before = len(grades.portal.methods())
    outcome = grades.round(user_id, COURSE_GRADES)

    assert outcome.logins == 1
    # One GET and one postback per course, on one logged-in session.
    methods = grades.portal.methods()[before:]
    posts = [path for method, path in methods if method == "POST"]
    assert len(posts) == 2
    # An element without a grade yet is not news.
    assert grades.take() == ["📝 CSE-40100.Computer Programming Lab: new grade: Quiz 3"]

    grades.course(MATH).rows[-1].grade = "18 / 20"
    grades.round(user_id, COURSE_GRADES)
    # A value-like element name is cut (T121 step 8).
    assert grades.take() == ["📝 MAT-20300.Mathematics III: new grade: Assignment 2"]
    allowed_for_the_notifier(grades.portal)


def test_a_transcript_change_is_one_message(grades: Harness) -> None:
    user_id = add_student(grades.engine, TRANSCRIPT)
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == []

    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == []

    # The whole result table is fingerprinted: a GPA change alone is news.
    grades.data.study_years[-1].gpa = "1.40"
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == ["🎓 Your transcript was updated."]

    grades.data.study_years[-1].rows.append(("CSEN 401 Lab", "A-", "4"))
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == ["🎓 Your transcript was updated."]
    allowed_for_the_notifier(grades.portal)


def test_a_locked_transcript_is_one_message_per_lock(
    grades: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def pending(*names: str) -> None:
        monkeypatch.setattr(
            "fake_portal.TRANSCRIPT_LOCKED_MESSAGE", LOCKED_BY + ".".join(names)
        )

    user_id = add_student(grades.engine, TRANSCRIPT)
    grades.round(user_id, TRANSCRIPT)

    pending("Fake Lecturer One", "Fake Lecturer Two")
    grades.data.transcript_locked = True
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == [
        "🔒 Your transcript is locked until you finish 2 evaluations"
    ]

    # Still locked, one evaluation done: no second message.
    grades.round(user_id, TRANSCRIPT)
    pending("Fake Lecturer Two")
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == []

    # Unlocked with the same results: nothing to say.
    grades.data.transcript_locked = False
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == []

    # A new year's lock is a new lock: one message again.
    grades.data.study_years.append(FakeStudyYear("13", "2026-2027"))
    pending("Fake Lecturer Three")
    grades.data.transcript_locked = True
    grades.round(user_id, TRANSCRIPT)
    assert grades.take() == [
        "🔒 Your transcript is locked until you finish 1 evaluation"
    ]
    allowed_for_the_notifier(grades.portal)


# No grade category runs without grade access (AC 3)


def test_no_grade_category_runs_without_grade_access(grades: Harness) -> None:
    user_id = add_student(grades.engine, *GRADES, grade_access=False)

    outcome = grades.round(user_id, *GRADES)

    assert not outcome.ran
    assert outcome.logins == 0
    assert grades.portal.requests == []
    with grades.engine.connect() as connection:
        stored = get_notification_settings(connection, user_id)
        scheduled = connection.execute(
            select(notify_schedule.c.category).where(
                notify_schedule.c.user_id == user_id
            )
        ).all()
    assert stored is not None and stored.categories == ()
    assert scheduled == []


# Two students with the same grade: different fingerprints (AC 5)


def test_two_students_with_the_same_grade_store_different_fingerprints(
    grades: Harness,
) -> None:
    first = add_student(grades.engine, MIDTERMS)
    second = add_student(grades.engine, MIDTERMS, chat=CHAT + 1)
    grades.round(first, MIDTERMS)
    grades.round(second, MIDTERMS)

    with grades.engine.connect() as connection:
        mine = get_fingerprints(connection, first, MIDTERMS)
        theirs = get_fingerprints(connection, second, MIDTERMS)
    assert len(mine) == len(theirs) == 2  # the course and the baseline mark
    assert not set(mine) & set(theirs)
    assert not set(mine.values()) & set(theirs.values())


# The distinctive values reach no message and no log (AC 2, AC 4, step 7)


_RECORD_FIELDS = frozenset(logging.makeLogRecord({}).__dict__) | {"message"}


def test_distinctive_values_reach_no_message_and_no_log(
    grades: Harness,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    user_id = add_student(grades.engine, *GRADES)
    grades.round(user_id, *GRADES)

    # Every grade check has news: a midterm, a transcript change and, above
    # the summary threshold, six course grades in one summary.
    grades.course(CSEN).percentage = "93.0000"
    grades.data.study_years[-1].rows.append(("CSEN 401 Lab", "17.25", "4"))
    grades.course(CSEN).rows.extend(
        FakeGradeRow("Quiz", f"Quiz {n} (17.25/20)", "17.25 / 20", "Fake TA One")
        for n in range(3, 9)
    )
    grades.round(user_id, *GRADES)
    sent = grades.take()
    assert sorted(sent) == sorted(
        [
            "📝 CSE-40100.Computer Programming Lab: midterm grade is out",
            "🎓 Your transcript was updated.",
            "📢 6 new items in 1 course: CSE-40100.Computer Programming Lab",
        ]
    )

    # A 401 stopped notifications and the student turned them back on (T123):
    # the news found while they were stopped is one summary, course names only.
    with grades.engine.begin() as connection:
        connection.execute(
            update(users)
            .where(users.c.id == user_id)
            .values(rearmed_at=grades.at + timedelta(minutes=1))
        )
    grades.course(CSEN).percentage = "93.2500"
    grades.data.study_years[-1].rows.append(("CSEN 402 Lab", "93%", "4"))
    grades.course(CSEN).rows.append(
        FakeGradeRow("Quiz", "Quiz 10 (17.25/20)", "17.25 / 20", "Fake TA One")
    )
    grades.round(user_id, *GRADES)
    rearmed = grades.take()
    assert rearmed[0] == BACK_ON
    [catch_up] = rearmed[1:]
    assert catch_up.startswith("📢 While notifications were stopped: 3 updates")
    sent += rearmed

    # The lock message, and a failing check's log line.
    monkeypatch.setattr(
        "fake_portal.TRANSCRIPT_LOCKED_MESSAGE", LOCKED_BY + "Fake Lecturer One"
    )
    grades.data.transcript_locked = True
    grades.course(MATH).rows.append(FakeGradeRow("Quiz", "Quiz 9", "93%", "Fake"))
    # A percentage the parser refuses: the midterm check fails and logs.
    grades.course(MATH).percentage = "1.37 pts"
    grades.round(user_id, *GRADES)
    sent += grades.take()

    assert "🔒 Your transcript is locked until you finish 1 evaluation" in sent
    for message in sent:
        assert not re.search(r"17|25|93|1\.37", message), message
    logged = [record.getMessage() for record in caplog.records] + [
        str(value)
        for record in caplog.records
        for name, value in record.__dict__.items()
        if name not in _RECORD_FIELDS
    ]
    assert caplog.records
    for line in logged:
        for value in DISTINCTIVE:
            assert value not in line, line
