"""The OAuth tables `oauth_clients` and `oauth_tokens` (T052, D04).

`oauth_tokens` holds authorization codes, access tokens and refresh tokens by the
SHA-256 hash of the token only. The token, and the per-connection vault key inside
it, are never stored (docs/engineering/security.md#password-vault). Likewise
`oauth_clients` holds only the SHA-256 of a client secret.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    MetaData,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData()

# Mirrors migrations 0004, 0005 and 0009; Core only, no ORM.
oauth_clients = Table(
    "oauth_clients",
    metadata,
    Column("client_id", Text, primary_key=True),
    Column("metadata", JSONB, nullable=False),
    # SHA-256 of a confidential client's secret (auth/oauth.py hash_client_secret);
    # null for a public client. The secret itself is never stored (migration 0009).
    Column("client_secret_hash", LargeBinary),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "NOT (metadata ? 'client_secret')",
        name="oauth_clients_no_plain_secret_check",
    ),
)

oauth_tokens = Table(
    "oauth_tokens",
    metadata,
    Column("token_hash", LargeBinary, primary_key=True),
    Column("kind", Text, nullable=False),
    Column(
        "client_id",
        Text,
        ForeignKey("oauth_clients.client_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("connection_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("scopes", ARRAY(Text), nullable=False),
    Column("resource", Text, nullable=False),
    Column("code_challenge", Text),
    Column("redirect_uri", Text),
    Column("redirect_uri_provided_explicitly", Boolean),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    CheckConstraint(
        "kind IN ('auth_code', 'access', 'refresh')", name="oauth_tokens_kind_check"
    ),
    # Added by migration 0005 with `connections` (store/vault.py): a token belongs to
    # an existing connection, and its subject is that connection's user.
    ForeignKeyConstraint(
        ["connection_id", "user_id"],
        ["connections.id", "connections.user_id"],
        name="oauth_tokens_connection_fkey",
        ondelete="CASCADE",
    ),
    Index("oauth_tokens_connection_id_idx", "connection_id"),
    Index("oauth_tokens_expires_at_idx", "expires_at"),
)
