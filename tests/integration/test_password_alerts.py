"""The level 1 alert (T122, P13 R22, R23) with a fake clock, against the Postgres
named by DATABASE_URL: once per stop, whichever process saw the 401, held by quiet
hours and sent after them."""

import asyncio
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, text

from giu_cms_mcp.auth.notifier_vault import refuse_login
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.auth_alert import ALERT_WINDOW, due_password_alerts
from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import PASSWORD_STOPPED
from giu_cms_mcp.notify.service import PasswordAlerts
from giu_cms_mcp.notify.telegram import Entities, SendQueue, TelegramRejected
from giu_cms_mcp.store.notifications import (
    NotificationSettings,
    NotifyState,
    Upstream,
    link_chat,
    record_sent,
    record_sign_in,
    save_notification_settings,
    set_notify_state,
)
from giu_cms_mcp.store.vault import users

# 12:00 Cairo, outside the default quiet hours (00:00-07:00).
T0 = datetime(2026, 9, 1, 9, tzinfo=UTC)
CHAT = 5117
HASHER = NotifyHasher(Secret(b"k" * 32))


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


def add_student(
    engine: Engine,
    *,
    state: NotifyState = NotifyState.ON,
    chat: int | None = CHAT,
    quiet: tuple[time, time] | None = None,
) -> UUID:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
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


def refuse(engine: Engine, user_id: UUID, upstream: Upstream, at: datetime) -> None:
    """A 401 in either process (`LoginGuard` and `web`'s handlers both call it)."""
    with engine.begin() as connection:
        refuse_login(connection, user_id, upstream, at)


def send(engine: Engine, now: datetime) -> list[DueWarning]:
    due = due_password_alerts(engine, HASHER, now)
    with engine.begin() as connection:
        for alert in due:
            assert record_sent(connection, alert.user_id, alert.event_key, now)
    return due


def test_a_401_is_alerted_once_per_stop(engine: Engine) -> None:
    user_id = add_student(engine)
    assert send(engine, T0) == []

    refuse(engine, user_id, Upstream.CMS, T0)
    # A second 401 (the other system, or the other process) is the same stop.
    refuse(engine, user_id, Upstream.PORTAL, T0 + timedelta(minutes=1))

    [alert] = send(engine, T0 + timedelta(minutes=2))
    assert (alert.user_id, alert.chat_id, alert.text) == (
        user_id,
        CHAT,
        PASSWORD_STOPPED,
    )
    assert send(engine, T0 + timedelta(hours=1)) == []

    # Signing in again ends the stop; the next 401 is a new one.
    with engine.begin() as connection:
        record_sign_in(connection, user_id, T0 + timedelta(days=1))
        set_notify_state(connection, user_id, NotifyState.ON)
    assert send(engine, T0 + timedelta(days=1)) == []
    refuse(engine, user_id, Upstream.PORTAL, T0 + timedelta(days=30))
    [again] = send(engine, T0 + timedelta(days=30))
    assert again.event_key != alert.event_key


def test_a_portal_401_alone_is_alerted(engine: Engine) -> None:
    user_id = add_student(engine)
    refuse(engine, user_id, Upstream.PORTAL, T0)

    [alert] = send(engine, T0)
    assert alert.user_id == user_id


def test_the_alert_waits_for_the_end_of_quiet_hours(engine: Engine) -> None:
    # 02:00 Cairo, in the default quiet hours.
    night = datetime(2026, 9, 1, 23, tzinfo=UTC)
    user_id = add_student(engine)
    late_owl = add_student(engine, chat=CHAT + 1, quiet=(time(1), time(2)))
    refuse(engine, user_id, Upstream.CMS, night)
    refuse(engine, late_owl, Upstream.CMS, night)

    # 02:00 is past the late owl's quiet hours, not the default ones.
    assert [alert.user_id for alert in send(engine, night)] == [late_owl]
    assert send(engine, night + timedelta(hours=3)) == []
    # 07:00 Cairo: the held alert is rebuilt from `notify_state` and sent.
    [held] = send(engine, night + timedelta(hours=5))
    assert held.user_id == user_id


def test_no_alert_without_a_chat_with_notifications_off_or_after_the_window(
    engine: Engine,
) -> None:
    unlinked = add_student(engine, chat=None)
    off = add_student(engine, chat=CHAT + 1, state=NotifyState.OFF)
    old = add_student(engine, chat=CHAT + 2)
    refuse(engine, unlinked, Upstream.CMS, T0)
    refuse(engine, off, Upstream.CMS, T0)
    refuse(engine, old, Upstream.CMS, T0 - ALERT_WINDOW)

    assert send(engine, T0) == []


def test_the_service_queues_the_alert_and_records_it_only_when_sent(
    engine: Engine,
) -> None:
    user_id = add_student(engine)
    refuse(engine, user_id, Upstream.CMS, T0)
    sent: list[tuple[int, str]] = []
    error: list[Exception] = [TelegramRejected(400)]

    async def telegram(chat_id: int, message: str, entities: Entities) -> None:
        if error:
            raise error.pop()
        sent.append((chat_id, message))

    queue = SendQueue(telegram, per_chat_interval=0.0)
    alerts = PasswordAlerts(engine, HASHER, queue, lambda: T0)

    async def go() -> list[int]:
        queued = [await alerts.run_once()]
        await queue.drain()
        queued.append(await alerts.run_once())
        queued.append(await alerts.run_once())
        await queue.drain()
        queued.append(await alerts.run_once())
        return queued

    # Refused, so queued again; still in the queue, so not twice; then recorded.
    assert asyncio.run(go()) == [1, 1, 0, 0]
    assert sent == [(CHAT, PASSWORD_STOPPED)]
