"""How many students use the server, as totals only (T142).

The worker logs these numbers as `usage_snapshot` for the owner's dashboard
(docs/engineering/operations.md#owner-dashboard). Nothing here returns or logs a
student, a connection or a chat: only counts leave the database.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Engine, ScalarSelect, and_, func, select

from giu_cms_mcp.store.notifications import NotifyState, telegram_links
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME, connections, users


@dataclass(frozen=True, slots=True)
class UsageCounts:
    """Totals at one moment. A student with several AI apps counts once in every
    `students_*` number."""

    students_connected: int
    """Students with at least one usable connection: `active`, and used in the last
    90 days (`UNUSED_CONNECTION_LIFETIME`)."""
    students_active_24h: int
    """Of those, the ones who signed in or asked for something that needed their CMS
    or portal login. `connections.last_used_at` is written at most once an hour, and
    not by an answer that came only from stored data, so this can be a little low."""
    students_active_7d: int
    students_sign_in_needed: int
    """Students whose every connection stopped because the university refused their
    password, until they sign in again or the connection is deleted."""
    connections_active: int
    """Usable AI-app connections; one student can have several."""
    telegram_linked: int
    """Students with a linked Telegram chat, whether notifications are on or off."""
    notifications_on: int
    notifications_stopped: int
    """Students whose notifications stopped because their password was refused."""


def count_usage(engine: Engine, now: datetime) -> UsageCounts:
    """The totals at `now`, read in one statement."""
    usable = and_(
        connections.c.status == "active",
        connections.c.last_used_at > now - UNUSED_CONNECTION_LIFETIME,
    )
    per_student = (
        select(
            func.count().filter(usable).label("usable"),
            func.count().filter(connections.c.status == "invalid").label("invalid"),
            func.max(connections.c.last_used_at).filter(usable).label("last_used_at"),
        )
        .group_by(connections.c.user_id)
        .subquery()
    )
    per = per_student.c

    def students(state: NotifyState) -> ScalarSelect[int]:
        return (
            select(func.count())
            .select_from(users)
            .where(users.c.notify_state == state)
            .scalar_subquery()
        )

    with engine.connect() as connection:
        row = connection.execute(
            select(
                func.count().filter(per.usable > 0),
                func.count().filter(per.last_used_at > now - timedelta(hours=24)),
                func.count().filter(per.last_used_at > now - timedelta(days=7)),
                func.count().filter(per.usable == 0, per.invalid > 0),
                func.coalesce(func.sum(per.usable), 0),
                select(func.count()).select_from(telegram_links).scalar_subquery(),
                students(NotifyState.ON),
                students(NotifyState.AUTH_STOPPED),
            )
        ).one()
    return UsageCounts(*(int(value) for value in row))
