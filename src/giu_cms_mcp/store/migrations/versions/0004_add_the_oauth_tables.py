"""Add the OAuth tables `oauth_clients` and `oauth_tokens` (T052, D04).

Tokens are stored by hash only. `oauth_tokens.connection_id` has no foreign key yet:
`connections` comes with the vault (T054), which adds it. Until then the token row
also holds the user ID, the token's subject.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.Text, primary_key=True),
        sa.Column("metadata", postgresql.JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_table(
        "oauth_tokens",
        sa.Column("token_hash", sa.LargeBinary, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column(
            "client_id",
            sa.Text,
            sa.ForeignKey(
                "oauth_clients.client_id",
                name="oauth_tokens_client_id_fkey",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("connection_id", sa.Uuid, nullable=False),
        sa.Column("user_id", sa.Uuid, nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("resource", sa.Text, nullable=False),
        sa.Column("code_challenge", sa.Text, nullable=True),
        sa.Column("redirect_uri", sa.Text, nullable=True),
        sa.Column("redirect_uri_provided_explicitly", sa.Boolean, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('auth_code', 'access', 'refresh')",
            name="oauth_tokens_kind_check",
        ),
    )
    op.create_index("oauth_tokens_connection_id_idx", "oauth_tokens", ["connection_id"])
    op.create_index("oauth_tokens_expires_at_idx", "oauth_tokens", ["expires_at"])


def downgrade() -> None:
    op.drop_table("oauth_tokens")
    op.drop_table("oauth_clients")
