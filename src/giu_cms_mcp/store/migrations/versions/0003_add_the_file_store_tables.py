"""Add the shared file cache tables `files` and `file_pages` (D06, D12).

Also adds the foreign key from `jobs.file_id` to `files`, which 0002 left out because
`files` didn't exist yet (T027 Q1). `file_pages.tsv` and its index come with T043.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("course_id", sa.Integer, nullable=True),
        sa.Column("season_id", sa.Integer, nullable=True),
        sa.Column("week_id", sa.Integer, nullable=True),
        sa.Column("ext", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="queued"),
        sa.Column("page_count", sa.Integer, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("original_path", sa.Text, nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("url", name="files_url_key"),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed')",
            name="files_status_check",
        ),
    )
    op.create_table(
        "file_pages",
        sa.Column(
            "file_id",
            sa.BigInteger,
            sa.ForeignKey(
                "files.id", name="file_pages_file_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("inner_path", sa.Text, nullable=False, server_default=""),
        sa.Column("page_no", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False, server_default=""),
        sa.Column("ocr", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("has_images", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("image_path", sa.Text, nullable=True),
        sa.PrimaryKeyConstraint(
            "file_id", "inner_path", "page_no", name="file_pages_pkey"
        ),
    )
    # Jobs queued before `files` existed can't point at a file (only dev and test
    # databases have any), so they are removed before the foreign key is added.
    op.execute("DELETE FROM jobs WHERE file_id NOT IN (SELECT id FROM files)")
    op.create_foreign_key("jobs_file_id_fkey", "jobs", "files", ["file_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("jobs_file_id_fkey", "jobs", type_="foreignkey")
    op.drop_table("file_pages")
    op.drop_table("files")
