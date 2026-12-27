"""`sync_state`: where each user's `sync` stopped (T049, P05,
data-model.md#sync_state).

A sync fetches the course pages of its scope, then, with `include_files`, each
page's files. It runs in the `sync` call and for a short time after the replies to
the student's later calls (`loading`). So it stops often, and this table keeps the
next step (`SyncPosition`) for the next call.
The row holds course and file positions only: no credential, key or cookie.

`file_statuses` reads, for the scope's courses, the files the user has a
`file_access` record for and where each one is in the pipeline (`files.status`),
for the progress `sync` reports.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Engine,
    ForeignKey,
    PrimaryKeyConstraint,
    Table,
    Text,
    Uuid,
    and_,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert

from giu_cms_mcp.store.access import file_access
from giu_cms_mcp.store.cache import add_local_user, utc_now
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.oauth import metadata
from giu_cms_mcp.store.search import on_course_page
from giu_cms_mcp.store.vault import users

type SyncStatus = Literal["paused", "done"]
type PauseReason = Literal[
    "time", "session", "rate_limited", "cms_paused", "cms_unavailable"
]
PAUSE_REASONS: frozenset[str] = frozenset(
    {"time", "session", "rate_limited", "cms_paused", "cms_unavailable"}
)

# Mirrors migration 0015; Core only, no ORM.
sync_state = Table(
    "sync_state",
    metadata,
    Column(
        "user_id",
        Uuid,
        ForeignKey(users.c.id, ondelete="CASCADE"),
        nullable=False,
    ),
    Column("scope", JSONB, nullable=False),
    Column("position", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", name="sync_state_pkey"),
    CheckConstraint("status IN ('paused', 'done')", name="sync_state_status_check"),
)


@dataclass(frozen=True)
class SyncCourse:
    """One course page a sync covers: what `read_course_page` needs to read it."""

    course_id: int
    season_id: int
    code: str
    name: str
    current: bool
    """Whether `season_id` is the current season (it sets the page's cache TTL)."""


@dataclass(frozen=True)
class SyncScope:
    """What a sync covers: course pages, and with `include_files` their files."""

    courses: tuple[SyncCourse, ...]
    include_files: bool

    def same_as(self, other: "SyncScope") -> bool:
        """The same course pages and the same `include_files`, in any order."""
        return self.include_files == other.include_files and _ids(self) == _ids(other)


def _ids(scope: SyncScope) -> frozenset[tuple[int, int]]:
    return frozenset((c.course_id, c.season_id) for c in scope.courses)


@dataclass(frozen=True)
class SyncPosition:
    """The next step: course `course` of the scope, its page when `file` is
    None, else its `file`-th file link (videos left out)."""

    course: int = 0
    file: int | None = None
    skipped: int = 0
    """Course pages and files passed over: gone from the CMS, too large, ..."""
    reason: PauseReason | None = None
    """Why a paused sync stopped."""


@dataclass(frozen=True)
class SyncState:
    """A user's sync: its scope, where it is and when it last moved."""

    scope: SyncScope
    position: SyncPosition
    status: SyncStatus
    updated_at: datetime | None = None
    """Set by the store on save."""

    def at(self, position: SyncPosition, status: SyncStatus = "paused") -> "SyncState":
        return replace(self, position=position, status=status)


@dataclass(frozen=True)
class FileStatus:
    """A file the user can read in a synced course, and its `files.status`, or
    None while it isn't downloaded."""

    url: str
    status: str | None
    course_id: int
    season_id: int
    """The course page the link was last seen on."""


class SyncStore(Protocol):
    """Where each user's sync state is kept: `SyncStateStore` on Postgres, or a
    fake in tests. Synchronous; called in a worker thread."""

    def load(self, user_id: str) -> SyncState | None: ...

    def save(self, user_id: str, state: SyncState) -> None: ...

    def file_statuses(
        self, user_id: str, courses: Sequence[SyncCourse]
    ) -> list[FileStatus]: ...


class SyncStateStore:
    """`sync_state` on Postgres. Synchronous: callers run it in a thread.

    `user_id` is the calling user's internal ID (a UUID string in hosted mode). In
    dev mode, pass `local_user`: every caller is then that one account, whose
    `users` row is added on the first write (as in `UserCache`).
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

    def load(self, user_id: str) -> SyncState | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(
                    sync_state.c.scope,
                    sync_state.c.position,
                    sync_state.c.status,
                    sync_state.c.updated_at,
                ).where(sync_state.c.user_id == self._row_user(user_id))
            ).first()
        if row is None:
            return None
        return SyncState(
            scope=scope_from_json(row.scope),
            position=position_from_json(row.position),
            status="done" if row.status == "done" else "paused",
            updated_at=row.updated_at,
        )

    def save(self, user_id: str, state: SyncState) -> None:
        """Replace the user's sync state with `state`, updated now."""
        now = self._clock()
        values = {
            "user_id": self._row_user(user_id),
            "scope": scope_to_json(state.scope),
            "position": position_to_json(state.position),
            "status": state.status,
            "updated_at": now,
        }
        statement = insert(sync_state).values(values)
        statement = statement.on_conflict_do_update(
            constraint="sync_state_pkey",
            set_={k: statement.excluded[k] for k in values if k != "user_id"},
        )
        with self._engine.begin() as connection:
            if self._local_user is not None:
                add_local_user(connection, self._local_user, now)
            connection.execute(statement)

    def file_statuses(
        self, user_id: str, courses: Sequence[SyncCourse]
    ) -> list[FileStatus]:
        """The files of `courses` the user has a `file_access` record for and that
        are still on the course page, with their `files.status` (None if not
        downloaded), by URL."""
        if not courses:
            return []
        row_user = self._row_user(user_id)
        seen_in = or_(
            *(
                and_(
                    file_access.c.course_id == c.course_id,
                    file_access.c.season_id == c.season_id,
                )
                for c in courses
            )
        )
        query = (
            select(
                file_access.c.file_url,
                file_access.c.course_id,
                file_access.c.season_id,
                files.c.status,
            )
            .select_from(
                file_access.outerjoin(files, files.c.url == file_access.c.file_url)
            )
            .where(
                file_access.c.user_id == row_user,
                seen_in,
                on_course_page(row_user, file_access),
            )
            .order_by(file_access.c.file_url)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
        return [
            FileStatus(row.file_url, row.status, row.course_id, row.season_id)
            for row in rows
        ]

    def _row_user(self, user_id: str) -> UUID:
        return self._local_user if self._local_user is not None else UUID(user_id)

    def __repr__(self) -> str:
        return "SyncStateStore()"


def scope_to_json(scope: SyncScope) -> dict[str, Any]:
    return {
        "courses": [
            {
                "courseId": c.course_id,
                "seasonId": c.season_id,
                "code": c.code,
                "name": c.name,
                "current": c.current,
            }
            for c in scope.courses
        ],
        "includeFiles": scope.include_files,
    }


def scope_from_json(data: Any) -> SyncScope:
    return SyncScope(
        courses=tuple(
            SyncCourse(
                course_id=int(c["courseId"]),
                season_id=int(c["seasonId"]),
                code=str(c["code"]),
                name=str(c["name"]),
                current=bool(c["current"]),
            )
            for c in data["courses"]
        ),
        include_files=bool(data["includeFiles"]),
    )


def position_to_json(position: SyncPosition) -> dict[str, Any]:
    return {
        "course": position.course,
        "file": position.file,
        "skipped": position.skipped,
        "reason": position.reason,
    }


def position_from_json(data: Any) -> SyncPosition:
    file = data.get("file")
    reason = data.get("reason")
    return SyncPosition(
        course=int(data["course"]),
        file=None if file is None else int(file),
        skipped=int(data.get("skipped", 0)),
        reason=reason if reason in PAUSE_REASONS else None,
    )
