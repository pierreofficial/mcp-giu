"""Announcement history: `announcement_versions` (T045, data-model.md#announcement-history).

Each time a user's own request fetches a course page from the CMS, `record` compares
the announcements block (as Markdown) with that user's latest version for the course
and season, and stores a new version with a readable diff only when it changed. The
first version is the baseline, with no diff. There is no background polling and no
sharing: every row is keyed by the calling user's internal ID (D10). Every version
is kept until the user is deleted (`ON DELETE CASCADE`).

`take_changes` returns the diffs the user hasn't been shown yet ("changed since you
last looked") and marks the latest version as shown.

Tools don't use `AnnouncementHistory` directly: they go through `UserContext`, which
keys by the caller and keeps a database failure from failing the call.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Column,
    ColumnElement,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Table,
    Text,
    Uuid,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.announcement_diff import diff_announcements
from giu_cms_mcp.store.cache import DEV_USERNAME_KEY, utc_now
from giu_cms_mcp.store.oauth import metadata
from giu_cms_mcp.store.vault import users

# Mirrors migration 0012; Core only, no ORM.
announcement_versions = Table(
    "announcement_versions",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column(
        "user_id",
        Uuid,
        ForeignKey(users.c.id, ondelete="CASCADE"),
        nullable=False,
    ),
    Column("course_id", Integer, nullable=False),
    Column("season_id", Integer, nullable=False),
    Column("markdown", Text, nullable=False),
    Column("content_hash", LargeBinary, nullable=False),
    Column("seen_at", DateTime(timezone=True), nullable=False),
    Column("diff_from_previous", Text, nullable=True),
    Column("shown_at", DateTime(timezone=True), nullable=True),
    Index(
        "announcement_versions_user_course_idx",
        "user_id",
        "course_id",
        "season_id",
        "id",
    ),
)


@dataclass(frozen=True)
class AnnouncementChange:
    """One stored change: the diff from the previous version and when it was seen."""

    seen_at: datetime
    diff: str
    """A Markdown list, one line per change (`announcement_diff`)."""


@dataclass(frozen=True)
class SinceLastLooked:
    """What changed in a course's announcements since the user was last shown them."""

    changes: list[AnnouncementChange]
    """Oldest first; empty when nothing changed."""
    first_look: bool
    """No version of this course's announcements was shown to the user before: with
    no changes, tracking starts now (D10)."""


@dataclass(frozen=True)
class LatestVersion:
    """A user's latest stored version of a course's announcements."""

    seen_at: datetime
    diff: str | None
    """The diff from the version before it; `None` for the first version."""


def content_hash(markdown: str) -> bytes:
    return hashlib.sha256(markdown.encode()).digest()


class AnnouncementHistory:
    """`announcement_versions` on Postgres. Synchronous: callers run it in a thread.

    `user_id` is the calling user's internal ID (a UUID string in hosted mode). In
    dev mode, pass `local_user`: every caller is then that one account, whose
    `users` row is added on the first write (like `store.cache.UserCache`).
    """

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Callable[[], datetime] = utc_now,
        local_user: UUID | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._local_user = local_user

    def record(
        self, user_id: str, course_id: int, season_id: int, markdown: str
    ) -> bool:
        """Store `markdown` as the user's new version for the course and season if it
        differs from their latest one, with the diff from it. Returns whether a
        version was stored."""
        row_user = self._row_user(user_id)
        digest = content_hash(markdown)
        now = self._clock()
        with self._engine.begin() as connection:
            if self._local_user is not None:
                connection.execute(
                    insert(users)
                    .values(
                        id=self._local_user,
                        username_key=DEV_USERNAME_KEY,
                        created_at=now,
                        last_seen_at=now,
                    )
                    .on_conflict_do_nothing()
                )
            _lock(connection, row_user, course_id, season_id)
            latest = connection.execute(
                select(
                    announcement_versions.c.markdown,
                    announcement_versions.c.content_hash,
                )
                .where(*_course(row_user, course_id, season_id))
                .order_by(announcement_versions.c.id.desc())
                .limit(1)
            ).one_or_none()
            if latest is not None and latest.content_hash == digest:
                return False
            connection.execute(
                announcement_versions.insert().values(
                    user_id=row_user,
                    course_id=course_id,
                    season_id=season_id,
                    markdown=markdown,
                    content_hash=digest,
                    seen_at=now,
                    diff_from_previous=(
                        None
                        if latest is None
                        else diff_announcements(latest.markdown, markdown)
                    ),
                )
            )
        return True

    def take_changes(
        self, user_id: str, course_id: int, season_id: int
    ) -> SinceLastLooked | None:
        """The changes stored since the user was last shown this course's
        announcements, then the latest version marked as shown now. `None` when no
        version is stored (nothing to compare with)."""
        row_user = self._row_user(user_id)
        with self._engine.begin() as connection:
            _lock(connection, row_user, course_id, season_id)
            rows = connection.execute(
                select(
                    announcement_versions.c.id,
                    announcement_versions.c.seen_at,
                    announcement_versions.c.diff_from_previous,
                    announcement_versions.c.shown_at,
                )
                .where(*_course(row_user, course_id, season_id))
                .order_by(announcement_versions.c.id)
            ).all()
            if not rows:
                return None
            shown = [row.id for row in rows if row.shown_at is not None]
            last_shown = max(shown) if shown else None
            changes = [
                AnnouncementChange(row.seen_at, row.diff_from_previous)
                for row in rows
                if row.diff_from_previous is not None
                and (last_shown is None or row.id > last_shown)
            ]
            connection.execute(
                update(announcement_versions)
                .where(announcement_versions.c.id == rows[-1].id)
                .values(shown_at=self._clock())
            )
        return SinceLastLooked(changes, first_look=last_shown is None)

    def latest(
        self, user_id: str, course_id: int, season_id: int
    ) -> LatestVersion | None:
        """The user's latest version of the course's announcements, or `None` when
        none is stored. Read only: nothing is marked as shown (the notifier, T119)."""
        row_user = self._row_user(user_id)
        with self._engine.connect() as connection:
            row = connection.execute(
                select(
                    announcement_versions.c.seen_at,
                    announcement_versions.c.diff_from_previous,
                )
                .where(*_course(row_user, course_id, season_id))
                .order_by(announcement_versions.c.id.desc())
                .limit(1)
            ).one_or_none()
        return (
            None if row is None else LatestVersion(row.seen_at, row.diff_from_previous)
        )

    def _row_user(self, user_id: str) -> UUID:
        return self._local_user if self._local_user is not None else UUID(user_id)

    def __repr__(self) -> str:
        return "AnnouncementHistory()"


def _course(
    user_id: UUID, course_id: int, season_id: int
) -> tuple[ColumnElement[bool], ...]:
    return (
        announcement_versions.c.user_id == user_id,
        announcement_versions.c.course_id == course_id,
        announcement_versions.c.season_id == season_id,
    )


def _lock(
    connection: Connection, user_id: UUID, course_id: int, season_id: int
) -> None:
    """Serialize a user's concurrent calls on one course's history until commit."""
    key = f"announcements:{user_id}:{course_id}:{season_id}"
    connection.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
    )
