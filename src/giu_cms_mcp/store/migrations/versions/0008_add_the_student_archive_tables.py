"""Add the student archive: `files.source` and the `archive_entries` table (D13).

Archive files reuse `files`, `file_pages` and `jobs` (T075 Q1). `files.source` is
`cms` (the default, so existing CMS code is unchanged) or `archive`; an archive
file's `url` holds the key `archive:<sha256>`. `archive_entries` has one row per
file in the owner's folder and no `user_id`.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20 04:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "files",
        sa.Column("source", sa.Text, nullable=False, server_default="cms"),
    )
    op.create_check_constraint(
        "files_source_check", "files", "source IN ('cms', 'archive')"
    )
    # The key and the source must agree, so an archive file is never read as a CMS
    # URL and a CMS URL never looks like an archive key.
    op.create_check_constraint(
        "files_source_url_check",
        "files",
        "(source = 'archive') = (url LIKE 'archive:%')",
    )
    op.create_table(
        "archive_entries",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "file_id",
            sa.BigInteger,
            sa.ForeignKey("files.id", name="archive_entries_file_id_fkey"),
            nullable=False,
        ),
        sa.Column("rel_path", sa.Text, nullable=False),
        sa.Column("sha256", sa.Text, nullable=False),
        sa.Column("course_code", sa.Text, nullable=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("semester", sa.Text, nullable=True),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("rel_path", name="archive_entries_rel_path_key"),
        sa.CheckConstraint(
            "rel_path <> '' AND left(rel_path, 1) <> '/'",
            name="archive_entries_rel_path_check",
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name="archive_entries_sha256_check"
        ),
        sa.CheckConstraint(
            "kind IN ('exam', 'quiz', 'notes', 'course_material', 'thesis',"
            " 'internship')",
            name="archive_entries_kind_check",
        ),
        # Thesis and internship material has no course; everything else has one
        # (T076 Q1, Q3).
        sa.CheckConstraint(
            "(kind IN ('thesis', 'internship')) = (course_code IS NULL)",
            name="archive_entries_course_check",
        ),
    )
    op.create_index("archive_entries_sha256_idx", "archive_entries", ["sha256"])
    op.create_index("archive_entries_file_id_idx", "archive_entries", ["file_id"])


def downgrade() -> None:
    op.drop_index("archive_entries_file_id_idx", table_name="archive_entries")
    op.drop_index("archive_entries_sha256_idx", table_name="archive_entries")
    op.drop_table("archive_entries")
    # Archive rows mean nothing without `source` and their entries. Their originals
    # and page images stay on the volume.
    op.execute(
        "DELETE FROM jobs WHERE file_id IN (SELECT id FROM files"
        " WHERE source = 'archive')"
    )
    op.execute("DELETE FROM files WHERE source = 'archive'")
    op.drop_constraint("files_source_url_check", "files", type_="check")
    op.drop_constraint("files_source_check", "files", type_="check")
    op.drop_column("files", "source")
