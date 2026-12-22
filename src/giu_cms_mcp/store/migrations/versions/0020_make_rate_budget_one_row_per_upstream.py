"""Make `rate_budget` one token-bucket row per upstream (T116, D18 decision 5).

T113 created `rate_budget` with one row per upstream and second. T116 chose a
token-bucket row per upstream, locked with `SELECT ... FOR UPDATE` (D18 open point
1): the table is recreated in that shape and seeded with a row for `cms` and one for
`portal`. The old table was never written to, so nothing is carried over. The
table keeps its name, so the notifier's grants (`store/notifier_role.py`) still
cover it; `mcp-giu migrate` grants them again after every upgrade.

Times are seconds since the Unix epoch on the Postgres clock (`clock_timestamp()`),
so every process agrees on them.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-22 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, DOUBLE_PRECISION

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seconds(name: str) -> sa.Column[float]:
    return sa.Column(name, DOUBLE_PRECISION, nullable=True)


def _send_times(name: str) -> sa.Column[list[float]]:
    return sa.Column(
        name,
        ARRAY(DOUBLE_PRECISION),
        nullable=False,
        server_default=sa.text("'{}'"),
    )


def _counter(name: str) -> sa.Column[int]:
    return sa.Column(name, sa.BigInteger, nullable=False, server_default=sa.text("0"))


def upgrade() -> None:
    op.drop_table("rate_budget")
    op.create_table(
        "rate_budget",
        sa.Column("upstream", sa.Text, nullable=False),
        _seconds("tokens"),
        _seconds("tokens_at"),
        _send_times("sends"),
        _send_times("live_sends"),
        _seconds("background_tokens"),
        _seconds("background_tokens_at"),
        _send_times("background_sends"),
        _counter("live_sent"),
        _counter("live_refused"),
        _counter("background_sent"),
        sa.PrimaryKeyConstraint("upstream", name="rate_budget_pkey"),
        sa.CheckConstraint(
            "upstream IN ('cms', 'portal')", name="rate_budget_upstream_check"
        ),
        sa.CheckConstraint(
            "live_sent >= 0 AND live_refused >= 0 AND background_sent >= 0",
            name="rate_budget_counts_check",
        ),
    )
    op.execute("INSERT INTO rate_budget (upstream) VALUES ('cms'), ('portal')")


def downgrade() -> None:
    op.drop_table("rate_budget")
    op.create_table(
        "rate_budget",
        sa.Column("upstream", sa.Text, nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("live", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column(
            "background", sa.Integer, nullable=False, server_default=sa.text("0")
        ),
        sa.PrimaryKeyConstraint("upstream", "window_start", name="rate_budget_pkey"),
        sa.CheckConstraint(
            "upstream IN ('cms', 'portal')", name="rate_budget_upstream_check"
        ),
        sa.CheckConstraint(
            "live >= 0 AND background >= 0", name="rate_budget_counts_check"
        ),
    )
