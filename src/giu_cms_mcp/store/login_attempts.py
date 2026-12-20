"""The `login_attempts` table of the login attempt limiter (T055).

No plain username or IP: only keyed hashes of them (`KeyedHasher.username_key` and
`ip_key`, `giu_cms_mcp.auth.vault`). Rows are deleted once they are older than the
longest limit window (1 hour) (docs/engineering/data-model.md#login_attempts).
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Engine,
    Identity,
    Index,
    LargeBinary,
    Table,
    Text,
    delete,
)

from giu_cms_mcp.store.oauth import metadata

OUTCOMES = ("pending", "succeeded", "wrong_credentials", "cms_unavailable")
"""`pending`: allowed, and its CMS login hasn't answered yet. The others are
`giu_cms_mcp.web.login.LoginOutcome`."""

# Mirrors migration 0006; Core only, no ORM.
login_attempts = Table(
    "login_attempts",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("username_key", LargeBinary, nullable=False),
    Column("ip_key", LargeBinary, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("outcome", Text, nullable=False),
    CheckConstraint(
        "outcome IN ('pending', 'succeeded', 'wrong_credentials', 'cms_unavailable')",
        name="login_attempts_outcome_check",
    ),
    Index("login_attempts_username_key_at_idx", "username_key", "at"),
    Index("login_attempts_ip_key_at_idx", "ip_key", "at"),
    Index("login_attempts_at_idx", "at"),
)


def delete_login_attempts_before(engine: Engine, cutoff: datetime) -> int:
    """Delete the attempts made before `cutoff`; returns how many were deleted."""
    with engine.begin() as connection:
        return connection.execute(
            delete(login_attempts).where(login_attempts.c.at < cutoff)
        ).rowcount
