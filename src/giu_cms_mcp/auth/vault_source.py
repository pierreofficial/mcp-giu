"""The hosted credential source: the vault entry of the calling connection (T056).

Every tool call in hosted mode carries an access token (`GiuAccessToken`) whose
subject is the student's user ID and which holds the connection's ID and key.
For each CMS request the session pool asks this source for credentials, and it
opens that connection's vault entry with that key: the connection must still be
active, its `last_used_at` is updated (at most once an hour), and the pool gets
that connection's own username and NT hash. The pool keeps one CMS session per
student, shared by all their connections; whichever connection finds it expired
logs in again with its own entry (docs/engineering/architecture.md#tool-call-flow).

On the first CMS 401 the pool calls `mark_invalid`, which marks every connection
of the student invalid and deletes their vault entries (D04,
docs/engineering/security.md#lockout-protection).

Errors carry no secrets, and only error class names are logged.
"""

import logging
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

from giu_cms_mcp.auth.oauth import GiuAccessToken
from giu_cms_mcp.auth.vault import ConnectionInvalid, VaultError
from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.session_pool import CmsCredentials, ReconnectRequired
from giu_cms_mcp.config import Secret

logger = logging.getLogger(__name__)


class ConnectionCredentials(Protocol):
    """The part of the vault (`NtHashVault`) that tool calls use."""

    async def open(
        self, connection_id: UUID, connection_key: Secret[bytes]
    ) -> CmsCredentials: ...

    async def invalidate_user(self, user_id: UUID) -> int: ...


class VaultCredentialSource:
    """The session pool's `CredentialSource` in hosted mode."""

    def __init__(
        self,
        vault: ConnectionCredentials,
        *,
        access_token: Callable[[], AccessToken | None] = get_access_token,
    ) -> None:
        self._vault = vault
        self._access_token = access_token

    async def credentials(self, user_id: str) -> CmsCredentials:
        """The credentials of the connection that made this request.

        Raises `CmsAuthError` when the connection was invalidated after a 401 (the
        password changed) and `ReconnectRequired` when it has no usable vault entry
        (revoked, deleted, or not this connection's key).
        """
        token = self._access_token()
        if not isinstance(token, GiuAccessToken) or token.subject != user_id:
            # The bearer gate lets only this server's tokens through, and the user
            # ID is their subject, so this is a bug, not a student's mistake.
            logger.error("credentials_without_connection")
            raise ReconnectRequired()
        extra = {"client_id": token.client_id}
        try:
            return await self._vault.open(token.connection_id, token.connection_key)
        except ConnectionInvalid:
            logger.info("connection_invalid", extra=extra)
            raise CmsAuthError() from None
        except VaultError as exc:
            logger.warning(
                "connection_unusable", extra=extra | {"error": type(exc).__name__}
            )
            raise ReconnectRequired() from None

    async def mark_invalid(self, user_id: str) -> None:
        """The CMS rejected the student's password: end all their connections."""
        await self._vault.invalidate_user(UUID(user_id))

    def __repr__(self) -> str:
        return "VaultCredentialSource()"
