"""Connection-expiry warnings (T115, P13 R34, D18 decision 1.4).

The notifier's checks never count as use, so a student's connections still expire
90 days after they last used GIU MCP (`UNUSED_CONNECTION_LIFETIME`), and that
deletes everything, notifications included. A student with Telegram linked is
warned 7 days and 1 day before, once each.

`expiry_warning` is the pure rule. `due_expiry_warnings` applies it to every linked
student; the notifier's scheduler (T117) sends each warning and then calls
`record_sent` with its `event_key`, so a warning goes out at most once. The event
key includes the expiry time: once the student uses GIU MCP again the expiry moves,
so the old warnings no longer apply and new ones are due only before the new
expiry.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine

from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import expiry_warning_text
from giu_cms_mcp.store.notifications import linked_connection_use, was_sent
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME

EXPIRY_CATEGORY = "connection_expiry"
"""The `event_key` category of the warnings; not a setting the student can change."""

WARNING_DAYS = (7, 1)
"""How many days before the expiry each warning goes out, earliest first."""


@dataclass(frozen=True, slots=True)
class ExpiryWarning:
    days: int
    """7 or 1: which warning."""
    expires_at: datetime

    @property
    def text(self) -> str:
        return expiry_warning_text(self.days)


@dataclass(frozen=True, slots=True)
class DueWarning:
    """A warning to send to `chat_id`, then record with `record_sent`."""

    user_id: UUID
    chat_id: int
    event_key: bytes
    text: str


def expiry_warning(
    last_used_at: datetime | None, now: datetime
) -> ExpiryWarning | None:
    """The warning due now for a student whose newest active connection was last
    used at `last_used_at`: the 1-day one in the last day, the 7-day one in the six
    days before, otherwise `None`. Also `None` without an active connection or once
    it has expired (the worker deletes it)."""
    if last_used_at is None:
        return None
    expires_at = last_used_at + UNUSED_CONNECTION_LIFETIME
    left = expires_at - now
    if left <= timedelta(0):
        return None
    for days in sorted(WARNING_DAYS):
        if left <= timedelta(days=days):
            return ExpiryWarning(days, expires_at)
    return None


def warning_event_key(
    hasher: NotifyHasher, user_id: UUID, warning: ExpiryWarning
) -> bytes:
    return hasher.event_key(
        user_id,
        EXPIRY_CATEGORY,
        (str(warning.days), warning.expires_at.isoformat()),
    )


def due_expiry_warnings(
    engine: Engine, hasher: NotifyHasher, now: datetime
) -> list[DueWarning]:
    """Every expiry warning due now and not sent yet, one per linked student."""
    due = []
    with engine.connect() as connection:
        for use in linked_connection_use(connection):
            warning = expiry_warning(use.last_used_at, now)
            if warning is None:
                continue
            key = warning_event_key(hasher, use.user_id, warning)
            if was_sent(connection, use.user_id, key):
                continue
            due.append(DueWarning(use.user_id, use.chat_id, key, warning.text))
    return due
