"""Add `files.text_sha256`, the fingerprint of a file's normalised text (T080, D13).

An archive file that duplicates a CMS file in the shared cache is hidden at search
time: the same `sha256`, or the same extracted text after normalising whitespace and
case (P09 R9). Comparing whole texts at search time would read every CMS page, so
each file keeps the SHA-256 of its normalised text, set by the worker when the file
becomes `ready` (`store.files.page_text_sha256`) and null otherwise or when the text
is empty. Existing `ready` files are filled here with the same expression.

The two partial indexes serve the duplicate lookup, which only looks at CMS rows.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-20 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Same expression as giu_cms_mcp.store.files.page_text_sha256.
PAGE_TEXT_SHA256 = (
    "SELECT encode(sha256(convert_to(nullif(btrim(lower(regexp_replace("
    "string_agg(file_pages.text, ' ' ORDER BY file_pages.inner_path,"
    " file_pages.page_no), '\\s+', ' ', 'g'))), ''), 'UTF8')), 'hex')"
    " FROM file_pages WHERE file_pages.file_id = files.id"
)


def upgrade() -> None:
    op.add_column("files", sa.Column("text_sha256", sa.Text, nullable=True))
    op.execute(
        f"UPDATE files SET text_sha256 = ({PAGE_TEXT_SHA256}) WHERE status = 'ready'"
    )
    op.create_index(
        "files_cms_sha256_idx",
        "files",
        ["sha256"],
        postgresql_where=sa.text("source = 'cms'"),
    )
    op.create_index(
        "files_cms_text_sha256_idx",
        "files",
        ["text_sha256"],
        postgresql_where=sa.text("source = 'cms' AND text_sha256 IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("files_cms_text_sha256_idx", table_name="files")
    op.drop_index("files_cms_sha256_idx", table_name="files")
    op.drop_column("files", "text_sha256")
