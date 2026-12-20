"""Add `users.grade_access_at`: the student's grade access opt-in (T093, D16).

When the student's latest sign-in ticked "Let my assistant read my grades", or
`NULL` when it didn't: grade access is off by default, and each sign-in sets or
clears it (T093 Q1, Q2). It holds no grade, credential or key.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-21 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("grade_access_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "grade_access_at")
