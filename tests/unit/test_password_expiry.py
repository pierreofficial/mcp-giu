"""The password expiry estimate, its texts and the AI note (T123, P13 R24-R28)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fake_cms import HOME_PATH, FakeCms, Page
from mcp.client import Client
from tool_harness import HTML, FakeCredentialSource, fixture, text

from giu_cms_mcp.auth.password_expiry import (
    NOTE_INTERVAL,
    NOTE_RECHECK,
    PasswordNotes,
    estimate_expiry,
    expiry_note,
    note_due,
)
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, PasswordCycle, load_password_cycle
from giu_cms_mcp.notify.messages import (
    FORBIDDEN_SLOT_WORDS,
    password_expiry_warning,
    rearm_summary,
)
from giu_cms_mcp.notify.password_expiry import warning_stage
from giu_cms_mcp.server import create_server

CYCLE = PasswordCycle()
CHANGED = datetime(2026, 9, 1, 9, tzinfo=UTC)
EXPIRES = CHANGED + timedelta(days=30)


def test_the_estimate_is_the_change_plus_the_cycle() -> None:
    estimate = estimate_expiry(CHANGED, CYCLE, CHANGED + timedelta(days=27, hours=1))

    assert estimate is not None
    assert estimate.expires_at == EXPIRES
    # 2 days 23 hours left: rounded up.
    assert estimate.days_left == 3


def test_no_estimate_before_a_change_or_once_it_is_stale() -> None:
    assert estimate_expiry(None, CYCLE, CHANGED) is None
    # Past the expiry, but within a cycle of it: still an estimate, 0 days left.
    late = estimate_expiry(CHANGED, CYCLE, EXPIRES + timedelta(days=30))
    assert late is not None and late.days_left == 0
    # A whole cycle past the expiry with no 401: the guess was wrong (R28).
    assert (
        estimate_expiry(CHANGED, CYCLE, EXPIRES + timedelta(days=30, seconds=1)) is None
    )


@pytest.mark.parametrize(
    ("before", "due"),
    [
        (timedelta(days=4), False),
        (timedelta(days=3), True),
        (timedelta(hours=1), True),
        (timedelta(0), False),
        (-timedelta(days=1), False),
    ],
)
def test_the_note_is_due_within_note_days_of_the_expiry(
    before: timedelta, due: bool
) -> None:
    assert note_due(estimate_expiry(CHANGED, CYCLE, EXPIRES - before), CYCLE) is due


def test_the_note_names_the_days_and_nothing_else() -> None:
    assert expiry_note(1) == (
        "Note: your university password probably expires within about 1 day. "
        "Change it from a university PC."
    )
    assert "within about 3 days." in expiry_note(3)


@pytest.mark.parametrize(
    ("before", "stage"),
    [
        (timedelta(days=8), None),
        (timedelta(days=7), 7),
        (timedelta(days=4), 7),
        (timedelta(days=3), 3),
        (timedelta(hours=23), 1),
        (timedelta(0), None),
    ],
)
def test_the_warning_stage_is_the_smallest_reached(
    before: timedelta, stage: int | None
) -> None:
    estimate = estimate_expiry(CHANGED, CYCLE, EXPIRES - before)
    assert estimate is not None
    assert warning_stage(estimate, EXPIRES - before) == stage


def test_the_warning_text_has_the_days_and_the_cairo_date() -> None:
    # 22:30 UTC on 20 Jan is already 21 Jan in Cairo (UTC+2).
    expires_at = datetime(2027, 1, 20, 22, 30, tzinfo=UTC)

    assert password_expiry_warning(7, expires_at) == (
        "⏳ Your GIU password probably expires in about 7 days (around 21 Jan). "
        "Change it from a university PC before then."
    )
    assert "in about 1 day (" in password_expiry_warning(1, expires_at)


def test_the_rearm_summary_has_course_names_only() -> None:
    assert rearm_summary(["Math", "Physics", "Math", ""]) == (
        "📢 While notifications were stopped: 4 updates in 2 courses: Math and Physics"
    )
    assert not any(word in rearm_summary(["Math"]) for word in FORBIDDEN_SLOT_WORDS)


def test_the_cycle_is_configurable() -> None:
    assert load_password_cycle({}) == PasswordCycle(30, 3)
    assert load_password_cycle(
        {"PASSWORD_CYCLE_DAYS": "45", "PASSWORD_NOTE_DAYS": "5"}
    ) == PasswordCycle(45, 5)
    with pytest.raises(ConfigError, match="PASSWORD_CYCLE_DAYS"):
        load_password_cycle({"PASSWORD_CYCLE_DAYS": "0"})
    with pytest.raises(ConfigError, match="PASSWORD_NOTE_DAYS must be fewer"):
        load_password_cycle({"PASSWORD_CYCLE_DAYS": "3"})


class Clock:
    def __init__(self) -> None:
        self.now = EXPIRES - timedelta(days=2)
        self.seconds = 0.0

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.seconds += seconds


def notes(
    changed: dict[UUID, datetime | None], clock: Clock, reads: list[UUID]
) -> PasswordNotes:
    def read(user_id: UUID) -> datetime | None:
        reads.append(user_id)
        return changed[user_id]

    return PasswordNotes(
        read, CYCLE, now=lambda: clock.now, clock=lambda: clock.seconds
    )


def test_the_note_is_added_once_an_hour_per_connection() -> None:
    user = uuid4()
    clock = Clock()
    reads: list[UUID] = []
    source = notes({user: CHANGED}, clock, reads)

    assert source.note(str(user), "a") == expiry_note(2)
    assert source.note(str(user), "a") is None
    # Another connection of the same student gets it too.
    assert source.note(str(user), "b") == expiry_note(2)
    clock.advance(NOTE_INTERVAL - 1)
    assert source.note(str(user), "a") is None
    clock.advance(1)
    assert source.note(str(user), "a") == expiry_note(2)
    # The calls in between never read the database.
    assert reads == [user, user, user]


def test_no_note_outside_the_window_and_the_estimate_is_rechecked() -> None:
    user = uuid4()
    clock = Clock()
    clock.now = EXPIRES - timedelta(days=10)
    reads: list[UUID] = []
    source = notes({user: CHANGED}, clock, reads)

    assert source.note(str(user), "a") is None
    assert source.note(str(user), "a") is None
    assert len(reads) == 1
    # In the window by the next look-up.
    clock.now = EXPIRES - timedelta(days=1)
    clock.advance(NOTE_RECHECK)
    assert source.note(str(user), "a") == expiry_note(1)


def test_no_note_without_an_estimate() -> None:
    user = uuid4()
    source = notes({user: None}, Clock(), [])

    assert source.note(str(user), "a") is None


def test_tool_replies_carry_the_note_and_a_failure_changes_nothing(
    fake_cms: FakeCms,
) -> None:
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)
    user = uuid4()
    clock = Clock()

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    def broken(_: UUID) -> datetime | None:
        raise RuntimeError("database down")

    def replies(source: PasswordNotes) -> list[str]:
        server = create_server(
            FakeCredentialSource(),
            lambda _: str(user),
            pool_factory=pool_factory,
            password_notes=source,
        )

        async def run() -> list[str]:
            async with Client(server) as client:
                results = [await client.call_tool("list_courses", {}) for _ in "ab"]
            assert not any(result.is_error for result in results)
            return [text(result) for result in results]

        return asyncio.run(run())

    first, second = replies(notes({user: CHANGED}, clock, []))
    assert first.endswith(expiry_note(2))
    assert "2617" in first and expiry_note(2) not in second
    assert first.removesuffix("\n" + expiry_note(2)) == second

    failing = PasswordNotes(broken, CYCLE, now=lambda: clock.now)
    assert replies(failing) == [second, second]
