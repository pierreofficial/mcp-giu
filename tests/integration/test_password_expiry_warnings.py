"""The level 2 warnings and "back on" (T123, P13 R25, R26, R28) with a fake clock,
against the Postgres named by DATABASE_URL: 7, 3 and 1 days before the estimate,
once each, held by quiet hours; "back on" once per re-arm."""

import asyncio
import itertools
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, text, update

from giu_cms_mcp.config import PasswordCycle, Secret
from giu_cms_mcp.notify.back_on import BACK_ON_WINDOW, due_back_on
from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import BACK_ON
from giu_cms_mcp.notify.password_expiry import due_password_warnings
from giu_cms_mcp.notify.service import BackOnMessages, PasswordExpiryWarnings
from giu_cms_mcp.notify.telegram import Entities, SendQueue
from giu_cms_mcp.store.notifications import (
    NotificationSettings,
    NotifyState,
    link_chat,
    record_sent,
    save_notification_settings,
    set_notify_state,
)
from giu_cms_mcp.store.vault import users

# 12:00 Cairo, outside the default quiet hours (00:00-07:00).
T0 = datetime(2026, 9, 1, 9, tzinfo=UTC)
# 02:00 Cairo, in the default quiet hours.
NIGHT = datetime(2026, 9, 1, 23, tzinfo=UTC)
CHAT = 5123
HASHER = NotifyHasher(Secret(b"k" * 32))
CYCLE = PasswordCycle(cycle_days=90, note_days=7)
_chats = itertools.count(CHAT)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


def add_student(
    engine: Engine,
    *,
    expires_at: datetime | None,
    state: NotifyState = NotifyState.ON,
    chat: int | None = 0,
    quiet: tuple[time, time] | None = None,
) -> UUID:
    """A student whose password is estimated to expire at `expires_at`."""
    user_id = uuid4()
    if chat == 0:
        chat = next(_chats)
    changed_at = (
        None if expires_at is None else expires_at - timedelta(days=CYCLE.cycle_days)
    )
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
                password_changed_at=changed_at,
            )
        )
        set_notify_state(connection, user_id, state)
        if chat is not None:
            link_chat(connection, user_id, chat, T0)
        if quiet is not None:
            save_notification_settings(
                connection,
                user_id,
                NotificationSettings((), quiet_start=quiet[0], quiet_end=quiet[1]),
                T0,
            )
    return user_id


def record(engine: Engine, due: list[DueWarning], now: datetime) -> list[DueWarning]:
    with engine.begin() as connection:
        for warning in due:
            assert record_sent(connection, warning.user_id, warning.event_key, now)
    return due


def warn(engine: Engine, now: datetime) -> list[DueWarning]:
    return record(engine, due_password_warnings(engine, HASHER, CYCLE, now), now)


def back_on(engine: Engine, now: datetime) -> list[DueWarning]:
    return record(engine, due_back_on(engine, HASHER, now), now)


def rearm(engine: Engine, user_id: UUID, at: datetime) -> None:
    with engine.begin() as connection:
        connection.execute(
            update(users).where(users.c.id == user_id).values(rearmed_at=at)
        )


def test_the_warning_goes_7_3_and_1_days_before_once_each(engine: Engine) -> None:
    expires_at = T0 + timedelta(days=7)
    user_id = add_student(engine, expires_at=expires_at, chat=CHAT)
    assert warn(engine, T0 - timedelta(hours=1)) == []

    sent = []
    for now in [T0 + timedelta(days=d, hours=h) for d in range(8) for h in (0, 3)]:
        sent += [(now, w.user_id, w.chat_id, w.text) for w in warn(engine, now)]

    assert [(now - T0, chat) for now, _, chat, _ in sent] == [
        (timedelta(0), CHAT),
        (timedelta(days=4), CHAT),
        (timedelta(days=6), CHAT),
    ]
    assert all(sent_to == user_id for _, sent_to, _, _ in sent)
    texts = [message for *_, message in sent]
    assert "7 days" in texts[0] and "3 days" in texts[1] and "1 day" in texts[2]
    assert all("university PC" in message for message in texts)


def test_a_new_estimate_warns_again(engine: Engine) -> None:
    user_id = add_student(engine, expires_at=T0 + timedelta(days=7))
    [first] = warn(engine, T0)

    # The student changed the password; the next cycle ends 90 days later.
    with engine.begin() as connection:
        connection.execute(
            update(users)
            .where(users.c.id == user_id)
            .values(password_changed_at=T0 + timedelta(days=3))
        )
    later = T0 + timedelta(days=3 + CYCLE.cycle_days - 7)
    [again] = warn(engine, later)
    assert again.event_key != first.event_key


def test_a_missed_stage_is_skipped_not_sent_late(engine: Engine) -> None:
    # The notifier first sees the student 2 days before the estimate.
    add_student(engine, expires_at=T0 + timedelta(days=2))

    [warning] = warn(engine, T0)
    assert "2 days" in warning.text
    assert warn(engine, T0 + timedelta(hours=12)) == []
    [last] = warn(engine, T0 + timedelta(days=1))
    assert "1 day" in last.text
    assert warn(engine, T0 + timedelta(days=2)) == []


def test_no_warning_without_an_estimate_a_link_or_notifications_on(
    engine: Engine,
) -> None:
    add_student(engine, expires_at=None)
    # Stale: the student changed it without us seeing it (R28).
    add_student(engine, expires_at=T0 - timedelta(days=CYCLE.cycle_days + 1))
    add_student(engine, expires_at=T0 + timedelta(days=1), chat=None)
    for state in (NotifyState.OFF, NotifyState.PENDING, NotifyState.AUTH_STOPPED):
        add_student(engine, expires_at=T0 + timedelta(days=1), state=state)

    assert warn(engine, T0) == []


def test_the_warning_waits_for_the_end_of_quiet_hours(engine: Engine) -> None:
    user_id = add_student(engine, expires_at=NIGHT + timedelta(days=5))
    late_owl = add_student(
        engine, expires_at=NIGHT + timedelta(days=5), quiet=(time(1), time(2))
    )

    assert [w.user_id for w in warn(engine, NIGHT)] == [late_owl]
    [held] = warn(engine, NIGHT + timedelta(hours=5))
    assert held.user_id == user_id


def test_back_on_goes_once_per_re_arm_even_in_quiet_hours(engine: Engine) -> None:
    user_id = add_student(engine, expires_at=None, chat=CHAT)
    assert back_on(engine, NIGHT) == []

    rearm(engine, user_id, NIGHT)
    [message] = back_on(engine, NIGHT + timedelta(minutes=1))
    assert (message.user_id, message.chat_id, message.text) == (
        user_id,
        CHAT,
        BACK_ON,
    )
    assert back_on(engine, NIGHT + timedelta(minutes=2)) == []

    # The next stop and sign-in is a new re-arm.
    rearm(engine, user_id, NIGHT + timedelta(days=30))
    [again] = back_on(engine, NIGHT + timedelta(days=30))
    assert again.event_key != message.event_key


def test_no_back_on_after_the_window_or_when_not_on(engine: Engine) -> None:
    old = add_student(engine, expires_at=None)
    off = add_student(engine, expires_at=None, state=NotifyState.OFF)
    rearm(engine, old, T0 - BACK_ON_WINDOW)
    rearm(engine, off, T0)

    assert back_on(engine, T0) == []


def test_the_services_queue_and_record_once_sent(engine: Engine) -> None:
    user_id = add_student(engine, expires_at=T0 + timedelta(days=3), chat=CHAT)
    rearm(engine, user_id, T0)
    sent: list[tuple[int, str]] = []

    async def telegram(chat_id: int, message: str, entities: Entities) -> None:
        sent.append((chat_id, message))

    queue = SendQueue(telegram, per_chat_interval=0.0)
    services = [
        BackOnMessages(engine, HASHER, queue, lambda: T0),
        PasswordExpiryWarnings(engine, HASHER, queue, CYCLE, lambda: T0),
    ]

    async def go() -> list[int]:
        queued = [await service.run_once() for service in services]
        # Still in the queue: not queued twice.
        queued += [await service.run_once() for service in services]
        await queue.drain()
        queued += [await service.run_once() for service in services]
        return queued

    assert asyncio.run(go()) == [1, 1, 0, 0, 0, 0]
    assert sent[0] == (CHAT, BACK_ON)
    assert sent[1][0] == CHAT and "3 days" in sent[1][1]
    assert len(sent) == 2
