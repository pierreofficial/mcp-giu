"""Add `telegram_links.display_name`: the Telegram name of the linked chat (T115).

The bot stores the first and last name Telegram sends with `/start <code>`, so the
student can check which account got linked (P13 R3, T111 F4): the tools and the
bot show it. It is untrusted text, at most 64 characters with control characters
removed (`store.notifications.clean_display_name`), and null when Telegram sent
none. Existing links keep a null name; nothing needs a backfill.

0020 is taken by T116 (the shared rate budget), which was written in parallel; this
revises 0019 so it applies on its own, and whichever lands second moves its
`down_revision` onto the other.

Revision ID: 0021
Revises: 0019
Create Date: 2026-12-22 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("telegram_links", sa.Column("display_name", sa.Text, nullable=True))


def downgrade() -> None:
    op.drop_column("telegram_links", "display_name")
