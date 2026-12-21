"""Add `jobs.priority`: the worker claims jobs by priority first (T101, D14).

Lower is claimed first: `extract` 0, `render` 1, `ocr` 2 (T101 Q4, Q5). Existing
rows get their kind's value. The queued-jobs index now matches the claim order:
priority, then due time, then id. A second partial index finds a file's queued and
running jobs, which tell its OCR batches still to run (T101 Q3).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-21 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("priority", sa.SmallInteger, nullable=False, server_default="0"),
    )
    op.execute(
        "UPDATE jobs SET priority = CASE kind"
        " WHEN 'render' THEN 1 WHEN 'ocr' THEN 2 ELSE 0 END"
    )
    op.drop_index("jobs_queued_idx", table_name="jobs")
    # The worker's claim query reads only queued jobs, by priority, then due time.
    op.create_index(
        "jobs_queued_idx",
        "jobs",
        ["priority", "run_after", "id"],
        postgresql_where=sa.text("status = 'queued'"),
    )
    # A file's OCR batches still to run: its pending pages and when it is ready.
    op.create_index(
        "jobs_active_file_idx",
        "jobs",
        ["file_id", "kind"],
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("jobs_active_file_idx", table_name="jobs")
    op.drop_index("jobs_queued_idx", table_name="jobs")
    op.create_index(
        "jobs_queued_idx",
        "jobs",
        ["run_after", "id"],
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_column("jobs", "priority")
