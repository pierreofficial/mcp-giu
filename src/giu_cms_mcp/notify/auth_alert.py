"""The level 1 alert: the student's password stopped working (T122, P13 R22, R23).

The first 401 from the CMS or the portal, seen by the notifier or by `web`, sets
`users.notify_state` to `auth_stopped` and the system's flag in the same
transaction (`auth.notifier_vault.refuse_login`). Nothing else is stored for the
alert (T111 F6): `due_password_alerts` rebuilds it from that state, so a 401 in
`web` is alerted the same way, and one held by quiet hours is found again after
they end.

A stop is identified by `portal_auth_failed_at`, which every 401 sets (a CMS 401
sets both flags) and which keeps the first time until the student signs in again
(`record_sign_in` clears it). The event key includes it, so each stop is alerted
once: the sent log keeps the key for 90 days, longer than `ALERT_WINDOW`.
"""

from datetime import UTC, datetime, timedelta
from datetime import time as day_time
from uuid import UUID

from sqlalchemy import Connection, Engine, select

from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import PASSWORD_STOPPED
from giu_cms_mcp.notify.round import quiet_until
from giu_cms_mcp.store.notifications import (
    DEFAULT_QUIET_END,
    DEFAULT_QUIET_START,
    NotifyState,
    get_notification_settings,
    telegram_links,
    was_sent,
)
from giu_cms_mcp.store.vault import users

PASSWORD_STOPPED_CATEGORY = "password_stopped"
"""The `event_key` category of the alert; not a setting the student can change."""

ALERT_WINDOW = timedelta(days=30)
"""A stop older than this is not alerted any more (the notifier was down or
paused all along): the sent log forgets keys after 90 days."""


def alert_event_key(hasher: NotifyHasher, user_id: UUID, stopped_at: datetime) -> bytes:
    return hasher.event_key(
        user_id, PASSWORD_STOPPED_CATEGORY, (stopped_at.astimezone(UTC).isoformat(),)
    )


def _in_quiet_hours(connection: Connection, user_id: UUID, now: datetime) -> bool:
    settings = get_notification_settings(connection, user_id)
    start: day_time | None = DEFAULT_QUIET_START
    end: day_time | None = DEFAULT_QUIET_END
    if settings is not None:
        start, end = settings.quiet_start, settings.quiet_end
    return quiet_until(now, start, end) is not None


def due_password_alerts(
    engine: Engine, hasher: NotifyHasher, now: datetime
) -> list[DueWarning]:
    """Every level 1 alert due now and not sent yet: one per linked student whose
    notifications a 401 stopped, outside their quiet hours."""
    due = []
    with engine.connect() as connection:
        rows = connection.execute(
            select(
                telegram_links.c.user_id,
                telegram_links.c.chat_id,
                users.c.portal_auth_failed_at,
            )
            .join(users, users.c.id == telegram_links.c.user_id)
            .where(
                users.c.notify_state == NotifyState.AUTH_STOPPED.value,
                users.c.portal_auth_failed_at > now - ALERT_WINDOW,
            )
            .order_by(telegram_links.c.user_id)
        ).all()
        for row in rows:
            key = alert_event_key(hasher, row.user_id, row.portal_auth_failed_at)
            if was_sent(connection, row.user_id, key):
                continue
            if _in_quiet_hours(connection, row.user_id, now):
                continue
            due.append(DueWarning(row.user_id, row.chat_id, key, PASSWORD_STOPPED))
    return due
