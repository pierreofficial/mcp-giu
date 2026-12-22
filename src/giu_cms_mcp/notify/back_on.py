"""✅ "Notifications are back on" after a re-arm (T123, T111 F12, P13 R25).

A sign-in after a 401 records `users.password_changed_at` and, if the student
accepts on the consent page, re-arms notifications and sets `users.rearmed_at`
(`auth.telegram_link`). The message goes to the linked chat once per re-arm (the
sent log keys it by `rearmed_at`), and is not held by quiet hours: the student
just signed in. The service queues it every minute (`due_back_on`), and a round
queues it first too (`back_on_for`, `notify.round`), so it comes before the
summary of what changed meanwhile (P13 R20).
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, select

from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import BACK_ON
from giu_cms_mcp.store.notifications import NotifyState, telegram_links, was_sent
from giu_cms_mcp.store.vault import users

BACK_ON_CATEGORY = "back_on"
"""The `event_key` category; not a setting the student can change."""
BACK_ON_WINDOW = timedelta(days=1)
"""A re-arm older than this gets no "back on" any more (the notifier was down)."""


def back_on_event_key(
    hasher: NotifyHasher, user_id: UUID, rearmed_at: datetime
) -> bytes:
    return hasher.event_key(
        user_id, BACK_ON_CATEGORY, (rearmed_at.astimezone(UTC).isoformat(),)
    )


def linked_on_students(
    connection: Connection, user_id: UUID | None = None
) -> Sequence[Row[Any, Any, Any, Any]]:
    """Linked students who are `on`: user ID, chat, `rearmed_at` and
    `password_changed_at`; one student's row if `user_id` is given."""
    query = (
        select(
            telegram_links.c.user_id,
            telegram_links.c.chat_id,
            users.c.rearmed_at,
            users.c.password_changed_at,
        )
        .join(users, users.c.id == telegram_links.c.user_id)
        .where(users.c.notify_state == NotifyState.ON.value)
        .order_by(telegram_links.c.user_id)
    )
    if user_id is not None:
        query = query.where(users.c.id == user_id)
    return connection.execute(query).all()


def _back_on(
    connection: Connection,
    hasher: NotifyHasher,
    row: Row[Any, Any, Any, Any],
    now: datetime,
) -> DueWarning | None:
    if row.rearmed_at is None or row.rearmed_at <= now - BACK_ON_WINDOW:
        return None
    key = back_on_event_key(hasher, row.user_id, row.rearmed_at)
    if was_sent(connection, row.user_id, key):
        return None
    return DueWarning(row.user_id, row.chat_id, key, BACK_ON)


def back_on_for(
    connection: Connection, hasher: NotifyHasher, user_id: UUID, now: datetime
) -> DueWarning | None:
    """The student's "back on" message if it is due and not sent yet."""
    for row in linked_on_students(connection, user_id):
        return _back_on(connection, hasher, row, now)
    return None


def due_back_on(
    engine: Engine, hasher: NotifyHasher, now: datetime
) -> list[DueWarning]:
    """Every "back on" message due now and not sent yet."""
    with engine.connect() as connection:
        due = [
            _back_on(connection, hasher, row, now)
            for row in linked_on_students(connection)
        ]
    return [message for message in due if message is not None]
