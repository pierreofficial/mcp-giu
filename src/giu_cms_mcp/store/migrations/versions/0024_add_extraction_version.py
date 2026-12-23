"""Add `files.extraction_version` and `file_pages.has_formula` (T144, D14).

`extraction_version` says which version of the text extraction read the file; the
worker reads files with an older one again when it has no job (`worker.reextract`).
Existing rows, and rows written by the previous image, get 0: read before versions.
`has_formula` marks a PDF page whose formulas don't survive as text.

Both columns have a constant default, so adding them rewrites no table, and the
previous image, which names its columns, reads and writes both tables as before.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-24 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "files",
        sa.Column(
            "extraction_version", sa.SmallInteger(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "file_pages",
        sa.Column(
            "has_formula", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("file_pages", "has_formula")
    op.drop_column("files", "extraction_version")
