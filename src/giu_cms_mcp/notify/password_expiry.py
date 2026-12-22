"""The level 2 password expiry warnings (T123, P13 R26, R28).

The estimate (`auth.password_expiry`) is `users.password_changed_at` plus the
cycle (`PASSWORD_CYCLE_DAYS`). The R26 warning goes 7, 3 and 1 days before it,
once each per estimate (the sent-log key has the stage and the estimated
expiry), to a linked student who is `on`, outside quiet hours. A stage missed
(the notifier was down, or quiet hours) is skipped for the next one, never sent
late: only the smallest stage reached is due. Nothing before the first observed
change or once the estimate is stale (R28).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine

from giu_cms_mcp.auth.password_expiry import ExpiryEstimate, estimate_expiry
from giu_cms_mcp.config import PasswordCycle
from giu_cms_mcp.notify.auth_alert import _in_quiet_hours
from giu_cms_mcp.notify.back_on import linked_on_students
from giu_cms_mcp.notify.expiry import DueWarning
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import password_expiry_warning
from giu_cms_mcp.store.notifications import was_sent

PASSWORD_EXPIRY_CATEGORY = "password_expiry"
"""The `event_key` category; not a setting the student can change."""
WARNING_DAYS = (7, 3, 1)
"""P13 R26: warn this many days before the estimated expiry."""


def warning_event_key(
    hasher: NotifyHasher, user_id: UUID, days: int, expires_at: datetime
) -> bytes:
    return hasher.event_key(
        user_id,
        PASSWORD_EXPIRY_CATEGORY,
        (str(days), expires_at.astimezone(UTC).isoformat()),
    )


def warning_stage(estimate: ExpiryEstimate, now: datetime) -> int | None:
    """The warning due now: the smallest of 7, 3 and 1 days whose time has come,
    or None before 7 days or once the estimated expiry has passed."""
    if now >= estimate.expires_at:
        return None
    reached = [
        days
        for days in WARNING_DAYS
        if estimate.expires_at - timedelta(days=days) <= now
    ]
    return min(reached) if reached else None


def due_password_warnings(
    engine: Engine, hasher: NotifyHasher, cycle: PasswordCycle, now: datetime
) -> list[DueWarning]:
    """Every R26 warning due now and not sent yet."""
    due = []
    with engine.connect() as connection:
        for row in linked_on_students(connection):
            estimate = estimate_expiry(row.password_changed_at, cycle, now)
            if estimate is None:
                continue
            days = warning_stage(estimate, now)
            if days is None:
                continue
            key = warning_event_key(hasher, row.user_id, days, estimate.expires_at)
            if was_sent(connection, row.user_id, key):
                continue
            if _in_quiet_hours(connection, row.user_id, now):
                continue
            text = password_expiry_warning(estimate.days_left, estimate.expires_at)
            due.append(DueWarning(row.user_id, row.chat_id, key, text))
    return due
