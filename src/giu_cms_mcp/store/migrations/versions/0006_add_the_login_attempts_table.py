"""Add the `login_attempts` table of the login attempt limiter (T055).

One row per login attempt that the limiter let through, keyed by keyed hashes of the
username and the client IP, never the plain values. Rows older than 1 hour are
deleted by the limiter.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20 05:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("username_key", sa.LargeBinary, nullable=False),
        sa.Column("ip_key", sa.LargeBinary, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.Text, nullable=False),
        sa.CheckConstraint(
            "outcome IN ('pending', 'succeeded', 'wrong_credentials', "
            "'cms_unavailable')",
            name="login_attempts_outcome_check",
        ),
    )
    op.create_index(
        "login_attempts_username_key_at_idx",
        "login_attempts",
        ["username_key", "at"],
    )
    op.create_index("login_attempts_ip_key_at_idx", "login_attempts", ["ip_key", "at"])
    op.create_index("login_attempts_at_idx", "login_attempts", ["at"])


def downgrade() -> None:
    op.drop_table("login_attempts")
