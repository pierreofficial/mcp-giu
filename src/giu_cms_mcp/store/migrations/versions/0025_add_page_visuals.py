"""Add `file_pages.visual`, `file_pages.visual_queued` and `files.visual_attempts` (T145).

`visual` says what a page shows that its text can't carry: `none`, `maybe` or
`important`; null means not checked yet. `visual_queued` marks an important page whose
image is still to be drawn, and `visual_attempts` counts how often the worker started
on the file without saving anything (`worker.visuals`).

The new columns are null or have a constant default, so adding them rewrites no table.
Existing rows, and rows the previous image writes, are null: the worker checks them
when it has no job. The previous image names its columns, so it reads and writes both
tables as before; it only shows an `image_path` set by the worker as if `view_page`
had rendered it.

The index holds only the pages with work left. It is empty when the worker is done, so
looking for the next file costs nothing.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-24 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("file_pages", sa.Column("visual", sa.Text()))
    op.add_column(
        "file_pages",
        sa.Column(
            "visual_queued", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "files",
        sa.Column(
            "visual_attempts", sa.SmallInteger(), nullable=False, server_default="0"
        ),
    )
    op.create_index(
        "ix_file_pages_visual_work",
        "file_pages",
        ["file_id"],
        postgresql_where=sa.text("visual IS NULL OR visual_queued"),
    )


def downgrade() -> None:
    op.drop_index("ix_file_pages_visual_work", table_name="file_pages")
    op.drop_column("files", "visual_attempts")
    op.drop_column("file_pages", "visual_queued")
    op.drop_column("file_pages", "visual")
