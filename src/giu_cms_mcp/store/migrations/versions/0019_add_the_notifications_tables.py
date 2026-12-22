"""Add the notifications tables and `users` columns (T113, D18).

Nine tables for opt-in Telegram notifications (M14): the linked chat and one-time
link codes, the student's settings, the notifications copy of their credential
(`notifier_vault`), the per-category schedule, keyed fingerprints of what was seen,
the highest feed item seen, the sent log, and the shared rate budget. Every
per-user table references `users.id` with `ON DELETE CASCADE`. No column holds a
grade value, a message text or a plain username: what was seen is kept only as an
HMAC with `notifier-hmac-key` (T111 F5).

`users` gains the sign-in health columns of D18 decision 2 for every student
(`last_auth_ok_at`, `cms_auth_failed_at`, `portal_auth_failed_at`,
`password_changed_at`) and `notify_state`. Existing rows get nulls, so no backfill
is needed.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-22 18:00:00.000000
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USER_COLUMNS = (
    "last_auth_ok_at",
    "cms_auth_failed_at",
    "portal_auth_failed_at",
    "password_changed_at",
)


def _user_id(table: str) -> sa.Column[Any]:
    return sa.Column(
        "user_id",
        sa.Uuid,
        sa.ForeignKey("users.id", name=f"{table}_user_id_fkey", ondelete="CASCADE"),
        nullable=False,
    )


def _timestamp(name: str, *, nullable: bool = False) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    for column in _USER_COLUMNS:
        op.add_column("users", _timestamp(column, nullable=True))
    op.add_column("users", sa.Column("notify_state", sa.Text, nullable=True))
    op.create_check_constraint(
        "users_notify_state_check",
        "users",
        "notify_state IN ('pending', 'on', 'auth_stopped', 'off')",
    )

    op.create_table(
        "telegram_links",
        _user_id("telegram_links"),
        sa.Column("chat_id", sa.BigInteger, nullable=False),
        _timestamp("linked_at"),
        sa.PrimaryKeyConstraint("user_id", name="telegram_links_pkey"),
        sa.UniqueConstraint("chat_id", name="telegram_links_chat_id_key"),
    )

    op.create_table(
        "telegram_link_codes",
        sa.Column("code_hash", sa.LargeBinary, nullable=False),
        _user_id("telegram_link_codes"),
        _timestamp("expires_at"),
        sa.PrimaryKeyConstraint("code_hash", name="telegram_link_codes_pkey"),
        sa.CheckConstraint(
            "octet_length(code_hash) = 32", name="telegram_link_codes_code_hash_check"
        ),
    )
    op.create_index(
        "telegram_link_codes_user_id_idx", "telegram_link_codes", ["user_id"]
    )
    op.create_index(
        "telegram_link_codes_expires_at_idx", "telegram_link_codes", ["expires_at"]
    )

    op.create_table(
        "notification_settings",
        _user_id("notification_settings"),
        sa.Column(
            "categories",
            ARRAY(sa.Text),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "quiet_start", sa.Time, nullable=True, server_default=sa.text("'00:00'")
        ),
        sa.Column(
            "quiet_end", sa.Time, nullable=True, server_default=sa.text("'07:00'")
        ),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("user_id", name="notification_settings_pkey"),
        # Quiet hours are both set or both off.
        sa.CheckConstraint(
            "(quiet_start IS NULL) = (quiet_end IS NULL)",
            name="notification_settings_quiet_hours_check",
        ),
    )

    op.create_table(
        "notifier_vault",
        _user_id("notifier_vault"),
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("nonce", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary, nullable=False),
        sa.Column("key_version", sa.Text, nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("user_id", name="notifier_vault_pkey"),
        sa.UniqueConstraint("id", name="notifier_vault_id_key"),
    )

    op.create_table(
        "notify_schedule",
        _user_id("notify_schedule"),
        sa.Column("category", sa.Text, nullable=False),
        _timestamp("next_due_at"),
        _timestamp("last_run_at", nullable=True),
        sa.Column("last_result", sa.Text, nullable=True),
        sa.PrimaryKeyConstraint("user_id", "category", name="notify_schedule_pkey"),
        sa.CheckConstraint(
            "last_result IN ('ok', 'baseline', 'closed', 'locked', 'rate_limited',"
            " 'error')",
            name="notify_schedule_last_result_check",
        ),
    )
    op.create_index(
        "notify_schedule_next_due_at_idx", "notify_schedule", ["next_due_at"]
    )

    op.create_table(
        "notify_fingerprints",
        _user_id("notify_fingerprints"),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("item_key", sa.LargeBinary, nullable=False),
        sa.Column("fingerprint", sa.LargeBinary, nullable=False),
        _timestamp("seen_at"),
        sa.PrimaryKeyConstraint(
            "user_id", "category", "item_key", name="notify_fingerprints_pkey"
        ),
        sa.CheckConstraint(
            "octet_length(item_key) = 32 AND octet_length(fingerprint) = 32",
            name="notify_fingerprints_hmac_check",
        ),
    )

    op.create_table(
        "notify_seen_feed",
        _user_id("notify_seen_feed"),
        sa.Column("max_notification_id", sa.BigInteger, nullable=False),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("user_id", name="notify_seen_feed_pkey"),
    )

    op.create_table(
        "notify_sent_log",
        _user_id("notify_sent_log"),
        sa.Column("event_key", sa.LargeBinary, nullable=False),
        _timestamp("sent_at"),
        sa.PrimaryKeyConstraint("user_id", "event_key", name="notify_sent_log_pkey"),
        sa.CheckConstraint(
            "octet_length(event_key) = 32", name="notify_sent_log_event_key_check"
        ),
    )
    op.create_index("notify_sent_log_sent_at_idx", "notify_sent_log", ["sent_at"])

    # Shared by web and the notifier (D18 decision 5); no personal data.
    op.create_table(
        "rate_budget",
        sa.Column("upstream", sa.Text, nullable=False),
        _timestamp("window_start"),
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


def downgrade() -> None:
    for table in (
        "rate_budget",
        "notify_sent_log",
        "notify_seen_feed",
        "notify_fingerprints",
        "notify_schedule",
        "notifier_vault",
        "notification_settings",
        "telegram_link_codes",
        "telegram_links",
    ):
        op.drop_table(table)
    op.drop_constraint("users_notify_state_check", "users", type_="check")
    op.drop_column("users", "notify_state")
    for column in reversed(_USER_COLUMNS):
        op.drop_column("users", column)
