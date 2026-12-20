"""Store OAuth client secrets as hashes (`oauth_clients.client_secret_hash`).

Dynamically registered clients' secrets were kept in plain text in
`oauth_clients.metadata`. This adds `client_secret_hash`, fills it with the
SHA-256 of each existing secret and removes the secret from the metadata, so
registered clients keep working with the secret they already have. A check
constraint keeps plain secrets out of the metadata from now on.

The downgrade drops the hashes. The plain secrets can't be restored, so clients
registered with a secret can no longer authenticate afterwards (the SDK refuses a
secret-based client without a stored secret) and must register again.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "oauth_clients", sa.Column("client_secret_hash", sa.LargeBinary, nullable=True)
    )
    # Same hash as giu_cms_mcp.auth.oauth.hash_client_secret: SHA-256 of UTF-8.
    op.execute(
        "UPDATE oauth_clients"
        " SET client_secret_hash ="
        " sha256(convert_to(metadata ->> 'client_secret', 'UTF8')),"
        " metadata = metadata - 'client_secret'"
        " WHERE metadata ? 'client_secret'"
    )
    op.create_check_constraint(
        "oauth_clients_no_plain_secret_check",
        "oauth_clients",
        "NOT (metadata ? 'client_secret')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "oauth_clients_no_plain_secret_check", "oauth_clients", type_="check"
    )
    op.drop_column("oauth_clients", "client_secret_hash")
