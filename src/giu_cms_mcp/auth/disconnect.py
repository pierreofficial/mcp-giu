"""Disconnect and data deletion (T057, P07 R11, R15, R16, P08).

There are three ways a connection ends:

- **Disconnect one connection.** The AI app revokes its token (`/revoke`), or
  reuses a spent code or refresh token. The OAuth provider revokes every token of
  the connection and calls `on_connection_revoked`, which is
  `Disconnector.connection_revoked` in the web process: it deletes the
  connection's row, and with it the vault entry and the tokens. The student's
  other connections keep working.
- **Disconnect all devices.** The disconnect page (`giu_cms_mcp.web.disconnect`)
  checks the student's username and password, then calls
  `Disconnector.disconnect_all`, which deletes the user with every connection,
  vault entry and token.
- **90 days unused.** The worker (T058) calls
  `giu_cms_mcp.store.vault.delete_expired_connections`, which deletes the expired
  connections (and invalid or revoked ones whose tokens are all dead), then each
  user left with none, under that user's row lock so a student who is signing in
  is never deleted.

When a student's last connection goes, the `users` row is deleted. Every per-user
table references `users` (or `connections`) with `ON DELETE CASCADE`, so all their
personal data goes with it; the shared file cache (`files`, `file_pages`) has no
user column and is kept (docs/engineering/data-model.md#retention-summary).

After each disconnect, `on_disconnected(user_id)` runs: the web process resets the
student's shared CMS session there (T056), so a session opened with a revoked
connection's credentials isn't kept.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID

logger = logging.getLogger(__name__)

DisconnectedHook = Callable[[UUID], Awaitable[None]]


class DisconnectVault(Protocol):
    """Where connections and users are deleted: `NtHashVault` (T054)."""

    async def delete_connection(self, connection_id: UUID) -> UUID | None:
        """Delete a connection, and its user if it was the last one.

        Returns the connection's user ID, or `None` if it didn't exist.
        """
        ...

    async def delete_user(self, user_id: UUID) -> bool:
        """Delete a user with all their connections and per-user rows."""
        ...


class Disconnector:
    """Ends connections: deletes their rows and resets the student's CMS session."""

    def __init__(
        self, vault: DisconnectVault, *, on_disconnected: DisconnectedHook | None = None
    ) -> None:
        self._vault = vault
        self._on_disconnected = on_disconnected

    async def connection_revoked(self, connection_id: UUID) -> None:
        """The provider's `on_connection_revoked` hook: delete the revoked connection.

        Its tokens are already revoked, so nothing needs its row any more.
        """
        user_id = await self._vault.delete_connection(connection_id)
        if user_id is None:
            return
        logger.info("connection_disconnected")
        await self._disconnected(user_id)

    async def disconnect_all(self, user_id: UUID) -> None:
        """End every connection of a student and delete all their personal data."""
        deleted = await self._vault.delete_user(user_id)
        logger.info("user_disconnected_all", extra={"user_existed": deleted})
        await self._disconnected(user_id)

    async def _disconnected(self, user_id: UUID) -> None:
        if self._on_disconnected is None:
            return
        try:
            await self._on_disconnected(user_id)
        except Exception as exc:  # noqa: BLE001 - the connection is already gone
            logger.error(
                "disconnected_hook_failed", extra={"error": type(exc).__name__}
            )
