"""Add `notification_settings.show_grade_values`: show grades in Telegram (T136).

A student who turns it on with `/grades on` gets their new midterm and course
grades in the message itself, as a Telegram spoiler; off, the message says only
that a grade is out, as before. Off by default, so existing rows keep today's
messages: nothing needs a backfill. The value itself is never stored.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-23 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "notification_settings",
        sa.Column(
            "show_grade_values",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("notification_settings", "show_grade_values")
