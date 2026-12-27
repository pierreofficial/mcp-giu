"""The file access rule: `file_access` (T042, D06, data-model.md#file_access).

Course files are downloaded, extracted and rendered once for everyone, keyed by
their URL. A student may only read one whose link appeared in a course page
fetched with their own CMS session: each such fetch records the page's file links
for that student here (`record`), and `read_file`, `view_page` and file search hits
check it (`has_access`, `readable_by`). No row means "not found", the same answer
as for a file that doesn't exist, so a reply never shows that a file is cached.

Rows never expire. Fetching the course page again refreshes `last_seen_at` (and
where the link was seen). They are deleted only with the student's data: the rows
reference `users` with `ON DELETE CASCADE`.

Tools don't use `FileAccess` directly: the course page read records through
`UserContext.record_file_access`, and the file tools check with
`UserContext.can_read_file`, both keyed by the caller.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Column,
    ColumnElement,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    PrimaryKeyConstraint,
    Table,
    Text,
    Uuid,
    exists,
    select,
)
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.parsers.course_page import CoursePage
from giu_cms_mcp.store.cache import add_local_user, utc_now
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.oauth import metadata
from giu_cms_mcp.store.vault import users

UPLOADS_PREFIX = "/Uploads/"

# Mirrors migration 0011; Core only, no ORM.
file_access = Table(
    "file_access",
    metadata,
    Column(
        "user_id",
        Uuid,
        ForeignKey(users.c.id, ondelete="CASCADE"),
        nullable=False,
    ),
    Column("file_url", Text, nullable=False),
    Column("content_id", Integer, nullable=False),
    Column("course_id", Integer, nullable=False),
    Column("season_id", Integer, nullable=False),
    Column("week_label", Text, nullable=False),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", "file_url", name="file_access_pkey"),
)


@dataclass(frozen=True)
class FileLink:
    """A file link on a course page, where it was seen."""

    url: str
    """The `/Uploads/...` path, as on the page (`files.url`)."""
    content_id: int
    course_id: int
    """The course page it was seen on (a reused file's URL may name another)."""
    season_id: int
    week_label: str
    """The week's start date, `YYYY-MM-DD`, as `get_course` heads the week."""


def file_links(page: CoursePage) -> list[FileLink]:
    """Every `/Uploads/` file link on `page`, once each, in page order."""
    links: dict[str, FileLink] = {}
    for week in page.weeks:
        for item in week.items:
            url = item.file_url
            if url is None or not url.startswith(UPLOADS_PREFIX) or url in links:
                continue
            links[url] = FileLink(
                url=url,
                content_id=item.content_id,
                course_id=page.course_id,
                season_id=page.season_id,
                week_label=week.start.isoformat(),
            )
    return list(links.values())


class FileAccess:
    """`file_access` on Postgres. Synchronous: callers run it in a thread.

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

    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        """Grant the user the files of `links`, seen now in a course page fetched
        with their session. A link seen before keeps its `first_seen_at`; its
        `last_seen_at` and where it was seen are updated."""
        if not links:
            return
        row_user = self.row_user(user_id)
        now = self._clock()
        statement = insert(file_access).values(
            [
                {
                    "user_id": row_user,
                    "file_url": link.url,
                    "content_id": link.content_id,
                    "course_id": link.course_id,
                    "season_id": link.season_id,
                    "week_label": link.week_label,
                    "first_seen_at": now,
                    "last_seen_at": now,
                }
                for link in links
            ]
        )
        statement = statement.on_conflict_do_update(
            constraint="file_access_pkey",
            set_={
                "content_id": statement.excluded.content_id,
                "course_id": statement.excluded.course_id,
                "season_id": statement.excluded.season_id,
                "week_label": statement.excluded.week_label,
                "last_seen_at": statement.excluded.last_seen_at,
            },
        )
        with self._engine.begin() as connection:
            if self._local_user is not None:
                add_local_user(connection, self._local_user, now)
            connection.execute(statement)

    def has_access(self, user_id: str, url: str) -> bool:
        """Whether the user has seen `url` in one of their own course page fetches."""
        with self._engine.connect() as connection:
            found = connection.execute(
                select(file_access.c.file_url).where(
                    file_access.c.user_id == self.row_user(user_id),
                    file_access.c.file_url == url,
                )
            ).first()
        return found is not None

    def last_link(
        self,
        user_id: str,
        course_id: int,
        season_id: int,
        *,
        content_id: int | None = None,
        url: str | None = None,
    ) -> str | None:
        """The file link the user last saw on a course page for the content `content_id`
        or with this `url`, which may be gone from the page since (T163)."""
        named = (
            file_access.c.content_id == content_id
            if url is None
            else file_access.c.file_url == url
        )
        with self._engine.connect() as connection:
            found: str | None = connection.execute(
                select(file_access.c.file_url)
                .where(
                    file_access.c.user_id == self.row_user(user_id),
                    file_access.c.course_id == course_id,
                    file_access.c.season_id == season_id,
                    named,
                )
                .order_by(file_access.c.last_seen_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        return found

    def readable_by(self, user_id: str) -> ColumnElement[bool]:
        """A SQL condition on `files`, true for the rows the user may read: add it
        to any query that returns shared file content (search hits, T044)."""
        return readable_by(self.row_user(user_id))

    def row_user(self, user_id: str) -> UUID:
        """The `users.id` the rows of `user_id` are stored under."""
        return self._local_user if self._local_user is not None else UUID(user_id)

    def __repr__(self) -> str:
        return "FileAccess()"


def readable_by(user_id: UUID) -> ColumnElement[bool]:
    """A SQL condition on `files`: the user (`users.id`) has a `file_access` row for
    the file's URL."""
    return exists().where(
        file_access.c.user_id == user_id, file_access.c.file_url == files.c.url
    )
