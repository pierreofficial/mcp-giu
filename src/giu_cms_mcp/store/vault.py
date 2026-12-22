"""The identity and vault tables `users`, `connections` and `vault_entries` (T054, D04).

`users` holds no plain username: only `username_key`, a keyed hash of it. The plain
username and the NT hash are inside `vault_entries.ciphertext`, encrypted with the
connection's key, which is not stored (docs/engineering/security.md#password-vault).

The retention helpers here touch rows only, never keys or plaintext, so the worker
(which must not import `giu_cms_mcp.auth`) can run them too (T058).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    and_,
    delete,
    exists,
    select,
)

from giu_cms_mcp.store.oauth import metadata, oauth_tokens

UNUSED_CONNECTION_LIFETIME = timedelta(days=90)
"""A connection not used for this long is deleted, with its entry (data-model)."""

# Mirrors migration 0005; Core only, no ORM. Shares the OAuth tables' metadata so the
# foreign keys between them resolve.
users = Table(
    "users",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("username_key", LargeBinary, nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    # Migration 0016 (T093): when the student's latest sign-in turned grade
    # access on; NULL means off.
    Column("grade_access_at", DateTime(timezone=True), nullable=True),
    # Migration 0019 (T113, D18 decision 2): sign-in health, for every student, and
    # the notifications state. Written through `store/notifications.py`.
    Column("last_auth_ok_at", DateTime(timezone=True), nullable=True),
    Column("cms_auth_failed_at", DateTime(timezone=True), nullable=True),
    Column("portal_auth_failed_at", DateTime(timezone=True), nullable=True),
    Column("password_changed_at", DateTime(timezone=True), nullable=True),
    Column("notify_state", Text, nullable=True),
    # Migration 0022 (T123): when notifications last turned back on after a 401.
    Column("rearmed_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "notify_state IN ('pending', 'on', 'auth_stopped', 'off')",
        name="users_notify_state_check",
    ),
)

connections = Table(
    "connections",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column(
        "client_id",
        Text,
        ForeignKey("oauth_clients.client_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_used_at", DateTime(timezone=True), nullable=False),
    Column("status", Text, nullable=False),
    CheckConstraint(
        "status IN ('active', 'invalid', 'revoked')", name="connections_status_check"
    ),
    # The target of oauth_tokens' (connection_id, user_id) foreign key.
    UniqueConstraint("id", "user_id", name="connections_id_user_id_key"),
    Index("connections_user_id_idx", "user_id"),
)

vault_entries = Table(
    "vault_entries",
    metadata,
    Column(
        "connection_id",
        Uuid,
        ForeignKey("connections.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("ciphertext", LargeBinary, nullable=False),
    Column("nonce", LargeBinary, nullable=False),
    Column("version", SmallInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


def delete_expired_connections(engine: Engine, now: datetime | None = None) -> int:
    """The retention sweep for the worker (T058): `delete_unused_connections` with
    the 90-day `UNUSED_CONNECTION_LIFETIME`, at `now` (default: the current time).

    A student whose last connection expires is deleted with all their per-user rows,
    which reference `users` with `ON DELETE CASCADE`; the shared file cache is kept
    (P07 R16, T057). Returns how many connections were deleted.
    """
    return delete_unused_connections(
        engine, now or datetime.now(UTC), UNUSED_CONNECTION_LIFETIME
    )


def delete_unused_connections(
    engine: Engine, now: datetime, lifetime: timedelta
) -> int:
    """Delete connections unused for `lifetime`, and revoked or invalid ones whose
    tokens have all expired or been revoked; then their users, with all their
    per-user rows, if they have no connection left (P07 R16). Returns how many
    connections were deleted.
    """
    live_token = exists().where(
        and_(
            oauth_tokens.c.connection_id == connections.c.id,
            oauth_tokens.c.revoked_at.is_(None),
            oauth_tokens.c.expires_at > now,
        )
    )
    with engine.begin() as connection:
        user_ids = (
            connection.execute(
                delete(connections)
                .where(
                    (connections.c.last_used_at <= now - lifetime)
                    | ((connections.c.status != "active") & ~live_token)
                )
                .returning(connections.c.user_id)
            )
            .scalars()
            .all()
        )
    for user_id in set(user_ids):
        delete_user_if_unused(engine, user_id)
    return len(user_ids)


def delete_user_if_unused(engine: Engine, user_id: UUID) -> None:
    """Delete a user without connections (P07 R16).

    The row lock comes first, in its own statement, so the check runs on a snapshot
    taken after any sign-in that held the lock has committed its new connection: a
    user who is signing in is never deleted.
    """
    with engine.begin() as connection:
        locked = connection.execute(
            select(users.c.id).where(users.c.id == user_id).with_for_update()
        ).scalar_one_or_none()
        if locked is None:
            return
        _delete_if_no_connections(connection, user_id)


def _delete_if_no_connections(connection: Connection, user_id: UUID) -> None:
    connection.execute(
        delete(users).where(
            users.c.id == user_id,
            ~exists().where(connections.c.user_id == user_id),
        )
    )
