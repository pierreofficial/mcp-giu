"""Add the per-user cache table `cache_entries` (T041).

One row per user and key: a parsed CMS result (never raw HTML) with when it was
fetched and when it expires. The rows go with their user (`ON DELETE CASCADE`).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cache_entries",
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id", name="cache_entries_user_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "key", name="cache_entries_pkey"),
    )
    op.create_index("cache_entries_expires_at_idx", "cache_entries", ["expires_at"])


def downgrade() -> None:
    op.drop_table("cache_entries")
