"""Grade access: whether grade tools may read the student's grades (T093, D16 7).

Off unless a sign-in sends the "Let my assistant read my grades" box ticked. The
login page shows the box ticked (T109) and the student can untick it; the
submitted box sets `users.grade_access_at` when ticked, and each sign-in sets or
clears it, so the latest sign-in decides for every AI app of the student (T093
Q1). No MCP tool can change it (Q2): the assistant can't turn it on by itself.

Grade results are cached per user only, for `GRADES_TTL`, under keys starting
with `GRADES_KEY_PREFIX` (Q4). Turning access off deletes them
(`set_grade_access`); while it is off, grade tools read neither the portal nor
the cache (`tools.grades.grade_access_on`).
"""

import logging
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Connection, Engine, delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.store.cache import cache_entries
from giu_cms_mcp.store.notifications import drop_grade_categories
from giu_cms_mcp.store.vault import users

logger = logging.getLogger(__name__)

GRADES_TTL = timedelta(minutes=30)
"""Grade results from the portal, per user only (T093 Q4)."""
GRADES_KEY_PREFIX = "grades:"
"""Every grade tool's cache keys start with this, so turning access off finds them."""
MIDTERM_RESULTS_KEY = f"{GRADES_KEY_PREFIX}midterm"


def set_grade_access(
    connection: Connection, user_id: UUID, *, on: bool, now: datetime
) -> None:
    """Turn the user's grade access on (from `now`) or off, in the caller's
    transaction. Off also deletes their cached grade results and removes the grade
    categories from their Telegram notifications (P13 R6, T115)."""
    connection.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(grade_access_at=now if on else None)
    )
    if not on:
        delete_grade_entries(connection, user_id)
        drop_grade_categories(connection, user_id, now)


def delete_grade_entries(connection: Connection, user_id: UUID) -> int:
    """Delete the user's cached grade results. Returns how many were deleted."""
    result = connection.execute(
        delete(cache_entries).where(
            cache_entries.c.user_id == user_id,
            cache_entries.c.key.startswith(GRADES_KEY_PREFIX, autoescape=True),
        )
    )
    return result.rowcount


class GradeAccess:
    """Whether a user has grade access, from `users.grade_access_at`. Synchronous:
    callers run it in a thread.

    `user_id` is the calling user's internal ID (a UUID string in hosted mode). An
    unknown user has no grade access.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def has_grade_access(self, user_id: str) -> bool:
        with self._engine.connect() as connection:
            granted = connection.execute(
                select(users.c.grade_access_at).where(users.c.id == UUID(user_id))
            ).scalar_one_or_none()
        return granted is not None

    def __repr__(self) -> str:
        return "GradeAccess()"


class LocalGradeAccess:
    """Dev mode's grade access: one account, set by `GIU_GRADE_ACCESS` (off by
    default). Synchronous: callers run it in a thread.

    With access off, the first check deletes the account's cached grade results
    (from a run that had it on), as a hosted sign-in without the box does. A
    database that can't be reached is logged and skipped: grade tools still
    answer that access is off.
    """

    def __init__(
        self,
        engine: Engine | None,
        *,
        local_user: UUID,
        on: bool,
    ) -> None:
        self._engine = engine
        self._local_user = local_user
        self._on = on
        self._cleared = on or engine is None

    def has_grade_access(self, user_id: str) -> bool:
        if not self._cleared and self._engine is not None:
            try:
                with self._engine.begin() as connection:
                    delete_grade_entries(connection, self._local_user)
                self._cleared = True
            except SQLAlchemyError as error:
                logger.warning(
                    "grade_cache_clear_failed",
                    extra={"error_type": type(error).__name__},
                )
        return self._on

    def __repr__(self) -> str:
        return f"LocalGradeAccess(on={self._on})"
