"""Add the full-text index: `search_docs` and `file_pages.tsv` (T043, D05).

`search_docs` holds each user's searchable announcements, course items and
notifications, one row per user and document; the rows go with their user
(`ON DELETE CASCADE`). Group-chat messages are never indexed (privacy): `kind`
only allows the three kinds above. File text is indexed once for everyone in
`file_pages.tsv`; search reaches it only through `file_access` (T042).

Both `tsv` columns are generated from the row's text with the `simple`
configuration, so every write fills them and existing pages are indexed by this
migration. Only the first 100,000 characters of a text are indexed, which keeps
a `tsvector` well under Postgres's 1 MB limit.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-20 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FILE_PAGE_TSV = "to_tsvector('simple'::regconfig, left(text, 100000))"
SEARCH_DOC_TSV = (
    "setweight(to_tsvector('simple'::regconfig, left(title, 1000)), 'A')"
    " || setweight(to_tsvector('simple'::regconfig, left(body, 100000)), 'B')"
)


def upgrade() -> None:
    op.create_table(
        "search_docs",
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id", name="search_docs_user_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("ref", JSONB, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column(
            "tsv", TSVECTOR, sa.Computed(SEARCH_DOC_TSV, persisted=True), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "key", name="search_docs_pkey"),
        sa.CheckConstraint(
            "kind IN ('announcement', 'item', 'notification')",
            name="search_docs_kind_check",
        ),
    )
    op.create_index(
        "search_docs_tsv_idx", "search_docs", ["tsv"], postgresql_using="gin"
    )
    op.add_column(
        "file_pages",
        sa.Column(
            "tsv", TSVECTOR, sa.Computed(FILE_PAGE_TSV, persisted=True), nullable=False
        ),
    )
    op.create_index("file_pages_tsv_idx", "file_pages", ["tsv"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("file_pages_tsv_idx", table_name="file_pages")
    op.drop_column("file_pages", "tsv")
    op.drop_table("search_docs")
