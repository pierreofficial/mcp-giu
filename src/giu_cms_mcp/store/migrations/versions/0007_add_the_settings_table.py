"""Add the `settings` table with the `cms_paused` kill switch, off (T060).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20 01:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "settings",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("value", JSONB, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    # Plain SQL, so offline (`--sql`) upgrades can render it too.
    op.execute(
        "INSERT INTO settings (key, value) VALUES ('cms_paused', 'false'::jsonb)"
    )


def downgrade() -> None:
    op.drop_table("settings")
