"""Add the announcement history table `announcement_versions` (T045).

One row per version of a course's announcements block that a user's own request
fetched: the block as Markdown, its hash, when it was first seen, the readable diff
from the user's previous version (null for the first) and when it was last shown.
Every version is kept until the user is deleted (`ON DELETE CASCADE`).

Revises 0010 directly: 0011 (T042, file access records) is developed in parallel,
and whichever merges second re-chains its `down_revision` onto the other.

Revision ID: 0012
Revises: 0010
Create Date: 2026-12-20 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "announcement_versions",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id",
                name="announcement_versions_user_id_fkey",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("course_id", sa.Integer, nullable=False),
        sa.Column("season_id", sa.Integer, nullable=False),
        sa.Column("markdown", sa.Text, nullable=False),
        sa.Column("content_hash", sa.LargeBinary, nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("diff_from_previous", sa.Text, nullable=True),
        sa.Column("shown_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "announcement_versions_user_course_idx",
        "announcement_versions",
        ["user_id", "course_id", "season_id", "id"],
    )


def downgrade() -> None:
    op.drop_table("announcement_versions")
