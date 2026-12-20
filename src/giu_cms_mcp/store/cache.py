"""The per-user cache: `cache_entries` (T041, data-model.md#per-user-cache).

Parsed CMS results (never raw HTML), one row per user and key, each with the time
it was fetched and the time it expires (the TTLs below, D05). Every read and write
is keyed by the calling user's internal ID, so one student's entry is never
returned to another. The rows reference `users` with `ON DELETE CASCADE`: a
deleted user's entries go with them.

Tools don't use `UserCache` directly: they call `UserContext.cached`, which keys
by the caller, handles `refresh: true` and serializes the parsed result.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Column,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Table,
    Text,
    Uuid,
    delete,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert

from giu_cms_mcp.store.oauth import metadata
from giu_cms_mcp.store.vault import users

type Json = dict[str, Any] | list[Any] | str | int | float | bool | None

COURSE_LIST_TTL = timedelta(hours=24)
"""The course list (home page and all-courses page)."""
COURSE_PAGE_TTL = timedelta(minutes=30)
"""A course page of the current season."""
PAST_COURSE_PAGE_TTL = timedelta(days=7)
"""A course page of a previous season, which no longer changes."""
NOTIFICATIONS_TTL = timedelta(minutes=10)
"""The notifications feed."""
UNSEEN_TTL = timedelta(minutes=10)
"""The home page's unseen content list (T047, used by T048)."""
CHAT_TTL = timedelta(minutes=5)
"""A page of a course's group chat."""
NOTIFICATION_TTL = timedelta(hours=24)
"""One notification's detail."""

COURSES_CURRENT_KEY = "courses:current"
COURSES_ALL_KEY = "courses:all"
NOTIFICATIONS_KEY = "notifications"
UNSEEN_KEY = "unseen"


def course_page_key(course_id: int, season_id: int) -> str:
    return f"course:{course_id}:{season_id}"


def notification_key(notification_id: int) -> str:
    return f"notification:{notification_id}"


def chat_key(course_id: int, season_id: int) -> str:
    """The prefix of a group chat's keys; `UserContext.cached` callers add the page."""
    return f"chat:{course_id}:{season_id}"


DEV_USERNAME_KEY = b"dev-mode"
"""`users.username_key` of the dev-mode account. Not 32 bytes long, so it can't be
the HMAC of a hosted student's username."""

# Mirrors migration 0010; Core only, no ORM. Shares the identity tables' metadata so
# the foreign key to `users` resolves.
cache_entries = Table(
    "cache_entries",
    metadata,
    Column(
        "user_id",
        Uuid,
        ForeignKey(users.c.id, ondelete="CASCADE"),
        nullable=False,
    ),
    Column("key", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("fetched_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", "key", name="cache_entries_pkey"),
    Index("cache_entries_expires_at_idx", "expires_at"),
)


@dataclass(frozen=True)
class CacheEntry:
    """A cached payload and how long ago it was fetched from the CMS."""

    payload: Json
    age: timedelta


def utc_now() -> datetime:
    return datetime.now(UTC)


class UserCache:
    """`cache_entries` on Postgres. Synchronous: callers run it in a thread.

    `user_id` is the calling user's internal ID (a UUID string in hosted mode). In
    dev mode, pass `local_user`: every caller is then that one account, whose
    `users` row is added on the first write.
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

    def get(self, user_id: str, key: str) -> CacheEntry | None:
        """The user's unexpired entry for `key`, or `None`."""
        now = self._clock()
        with self._engine.connect() as connection:
            row = connection.execute(
                select(cache_entries.c.payload, cache_entries.c.fetched_at).where(
                    cache_entries.c.user_id == self._row_user(user_id),
                    cache_entries.c.key == key,
                    cache_entries.c.expires_at > now,
                )
            ).one_or_none()
        if row is None:
            return None
        return CacheEntry(row.payload, max(now - row.fetched_at, timedelta(0)))

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None:
        """Store `payload` for the user under `key`, fetched now, for `ttl`."""
        row_user = self._row_user(user_id)
        now = self._clock()
        statement = insert(cache_entries).values(
            user_id=row_user,
            key=key,
            payload=payload,
            fetched_at=now,
            expires_at=now + ttl,
        )
        statement = statement.on_conflict_do_update(
            constraint="cache_entries_pkey",
            set_={
                "payload": statement.excluded.payload,
                "fetched_at": statement.excluded.fetched_at,
                "expires_at": statement.excluded.expires_at,
            },
        )
        with self._engine.begin() as connection:
            if self._local_user is not None:
                add_local_user(connection, self._local_user, now)
            connection.execute(statement)

    def _row_user(self, user_id: str) -> UUID:
        return self._local_user if self._local_user is not None else UUID(user_id)

    def __repr__(self) -> str:
        return "UserCache()"


def add_local_user(connection: Connection, user_id: UUID, now: datetime) -> None:
    """Add the dev-mode account's `users` row (`DEV_USERNAME_KEY`) if it is missing."""
    connection.execute(
        insert(users)
        .values(
            id=user_id,
            username_key=DEV_USERNAME_KEY,
            created_at=now,
            last_seen_at=now,
        )
        .on_conflict_do_nothing()
    )


def delete_expired_entries(engine: Engine, now: datetime) -> int:
    """Delete every user's entries expired at `now`, for the worker's hourly
    retention sweep (an expired entry is never returned anyway). Returns how many
    were deleted."""
    with engine.begin() as connection:
        result = connection.execute(
            delete(cache_entries).where(cache_entries.c.expires_at <= now)
        )
    return result.rowcount
