"""Add the identity and vault tables `users`, `connections` and `vault_entries` (T054).

`users` holds a keyed hash of the username, never the username. `vault_entries` holds
the username and NT hash encrypted with the connection's key, which lives only in the
connection's tokens. `oauth_tokens` gets the foreign key 0004 left out: a token belongs
to a stored connection, and its subject is that connection's user. Tokens issued before
this revision point at no stored connection, so they are deleted (their students sign
in again).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("username_key", sa.LargeBinary, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("username_key", name="users_username_key_key"),
    )
    op.create_table(
        "connections",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid,
            sa.ForeignKey(
                "users.id", name="connections_user_id_fkey", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column(
            "client_id",
            sa.Text,
            sa.ForeignKey(
                "oauth_clients.client_id",
                name="connections_client_id_fkey",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.CheckConstraint(
            "status IN ('active', 'invalid', 'revoked')",
            name="connections_status_check",
        ),
        sa.UniqueConstraint("id", "user_id", name="connections_id_user_id_key"),
    )
    op.create_index("connections_user_id_idx", "connections", ["user_id"])
    op.create_table(
        "vault_entries",
        sa.Column(
            "connection_id",
            sa.Uuid,
            sa.ForeignKey(
                "connections.id",
                name="vault_entries_connection_id_fkey",
                ondelete="CASCADE",
            ),
            primary_key=True,
        ),
        sa.Column("ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("nonce", sa.LargeBinary, nullable=False),
        sa.Column("version", sa.SmallInteger, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.execute("DELETE FROM oauth_tokens")
    op.create_foreign_key(
        "oauth_tokens_connection_fkey",
        "oauth_tokens",
        "connections",
        ["connection_id", "user_id"],
        ["id", "user_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "oauth_tokens_connection_fkey", "oauth_tokens", type_="foreignkey"
    )
    op.drop_table("vault_entries")
    op.drop_table("connections")
    op.drop_table("users")
