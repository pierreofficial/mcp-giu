"""Add `jobs.heartbeat_at`: the lease of a running job, for crash reclaim (T110).

The worker that holds a job renews `heartbeat_at` while it runs. A `running` job
whose lease is older than `JOB_LEASE_SECONDS` was left by a worker that died, and is
queued again or failed (T110 Q1-Q3). Rows claimed before this revision keep a null
`heartbeat_at`; the reclaim then uses `locked_at`, so no backfill is needed.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-22 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True)
    )
    # The reclaim reads only running jobs, by the age of their lease.
    op.create_index(
        "jobs_running_idx",
        "jobs",
        ["heartbeat_at"],
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("jobs_running_idx", table_name="jobs")
    op.drop_column("jobs", "heartbeat_at")
