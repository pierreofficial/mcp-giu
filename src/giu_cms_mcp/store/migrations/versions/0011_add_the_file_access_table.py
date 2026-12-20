"""Add the file access rule table `file_access` (T042, D06).

One row per user and file URL seen in a course page fetched with that user's own
CMS session. Rows don't expire; they go with their user (`ON DELETE CASCADE`).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "file_access",
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id", name="file_access_user_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("file_url", sa.Text, nullable=False),
        sa.Column("content_id", sa.Integer, nullable=False),
        sa.Column("course_id", sa.Integer, nullable=False),
        sa.Column("season_id", sa.Integer, nullable=False),
        sa.Column("week_label", sa.Text, nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "file_url", name="file_access_pkey"),
    )


def downgrade() -> None:
    op.drop_table("file_access")
