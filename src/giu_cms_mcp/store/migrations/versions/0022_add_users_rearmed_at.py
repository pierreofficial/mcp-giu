"""Add `users.rearmed_at`: when the student's notifications last turned back on (T123).

A sign-in after a 401 can turn notifications back on from `auth_stopped` (P13 R25,
F12). web sets this column then; the notifier reads it to send "notifications are
back on" once, keyed by its value in the sent log, and to send what changed while
notifications were stopped as one summary message (P13 R20, D18 decision 4).
Existing rows get null: no re-arm has happened yet, so nothing needs a backfill.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-23 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("rearmed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "rearmed_at")
