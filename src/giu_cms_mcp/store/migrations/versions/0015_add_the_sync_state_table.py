"""Add `sync_state`: where each user's `sync` stopped (T049, P05 R11).

One row per user: what the sync covers (`scope`), the next course and file to
fetch (`position`), and whether it is `paused` (it resumes on the student's next
tool call) or `done`. The row goes with its user (`ON DELETE CASCADE`). It holds
no credential, key or cookie.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-21 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sync_state",
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id", name="sync_state_user_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("scope", JSONB, nullable=False),
        sa.Column("position", JSONB, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", name="sync_state_pkey"),
        sa.CheckConstraint(
            "status IN ('paused', 'done')", name="sync_state_status_check"
        ),
    )


def downgrade() -> None:
    op.drop_table("sync_state")
