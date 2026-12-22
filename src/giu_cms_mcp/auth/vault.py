"""The NT-hash vault (T054, D04, P07, P08).

At sign-in the login page (T053) hands over the student's username and NT hash with
a new random 32-byte connection key. `NtHashVault.create_connection` then:

- finds or creates the student's user by `username_key`, a keyed hash
  (HMAC-SHA256 with the server's `GIU_HMAC_KEY`) of the normalised username, so no
  table holds the username;
- creates the connection and its vault entry: the username and NT hash encrypted
  together with AES-256-GCM under the connection key, with the connection and user
  IDs as associated data, so an entry can't be moved to another row.

The key is not stored: it goes into the connection's tokens (T052), so the database
alone can't decrypt anything. `open` decrypts an entry with the key from a token
(T056). A key opens its own connection's entry only.

The username, the NT hash and the key are never logged, and no error message holds
them (docs/engineering/security.md#password-vault).
"""

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.auth.notifier_vault import stop_after_auth_failure
from giu_cms_mcp.auth.oauth import CONNECTION_KEY_BYTES, ConnectionGrant
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.grade_access import set_grade_access
from giu_cms_mcp.store.notifications import Upstream, record_sign_in
from giu_cms_mcp.store.vault import (
    UNUSED_CONNECTION_LIFETIME,
    connections,
    delete_unused_connections,
    delete_user_if_unused,
    users,
    vault_entries,
)
from giu_cms_mcp.web.login import SignedInStudent

logger = logging.getLogger(__name__)

Clock = Callable[[], float]

VAULT_VERSION = 1
"""The crypto format of new entries: AES-256-GCM, 12-byte nonce, JSON plaintext."""
NONCE_BYTES = 12
MIN_HMAC_KEY_BYTES = 32

LAST_USED_RESOLUTION = timedelta(hours=1)
"""`open` updates `connections.last_used_at` at most this often per connection."""

_AAD_PREFIX = b"giu-vault-v1\x00"


class ConnectionStatus(StrEnum):
    ACTIVE = "active"
    INVALID = "invalid"
    """The CMS rejected the stored password (it changed): sign in again."""
    REVOKED = "revoked"


class VaultError(Exception):
    """The vault can't give the credentials of a connection.

    Messages never contain a username, an NT hash or a key.
    """


class VaultEntryNotFound(VaultError):
    """The connection doesn't exist, was revoked, or has no vault entry."""


class VaultKeyMismatch(VaultError):
    """The key doesn't decrypt the connection's entry: it is another connection's
    key, or the entry was altered or moved to another row."""


class ConnectionInvalid(VaultError):
    """The CMS rejected the connection's stored password: the student must sign in
    again (D04)."""


def normalize_username(username: str) -> str:
    """The form of a username that is hashed: NFKC, no surrounding spaces, case-folded.

    Active Directory usernames are case-insensitive, so `Jane.Doe` and `jane.doe`
    are the same student and the same user.
    """
    return unicodedata.normalize("NFKC", username).strip().casefold()


class KeyedHasher:
    """Keyed hashes (HMAC-SHA256 with the server's `GIU_HMAC_KEY`) of usernames and IPs.

    The same username always gives the same key, so it can be looked up, but without
    the server key it can't be reversed by hashing a list of usernames. A domain
    prefix keeps a username's hash from ever equalling an IP's. Also for the login
    limiter's `login_attempts` (T055).
    """

    __slots__ = ("_key",)

    def __init__(self, key: Secret[bytes]) -> None:
        if len(key.get_secret_value()) < MIN_HMAC_KEY_BYTES:
            raise ValueError(
                f"The HMAC key must be at least {MIN_HMAC_KEY_BYTES} bytes."
            )
        self._key = key

    def __repr__(self) -> str:
        return "KeyedHasher(***)"

    def username_key(self, username: Secret[str]) -> bytes:
        """`users.username_key` and `login_attempts.username_key` of a username."""
        normalized = normalize_username(username.get_secret_value())
        return self._digest(b"username\x00" + normalized.encode())

    def ip_key(self, ip: str) -> bytes:
        """`login_attempts.ip_key` of a client IP."""
        return self._digest(b"ip\x00" + ip.strip().lower().encode())

    def _digest(self, message: bytes) -> bytes:
        return hmac.new(self._key.get_secret_value(), message, hashlib.sha256).digest()


def _associated_data(connection_id: UUID, user_id: UUID) -> bytes:
    return _AAD_PREFIX + connection_id.bytes + user_id.bytes


def _aes(key: Secret[bytes]) -> AESGCM:
    raw = key.get_secret_value()
    if len(raw) != CONNECTION_KEY_BYTES:
        raise VaultKeyMismatch(f"A connection key is {CONNECTION_KEY_BYTES} bytes.")
    return AESGCM(raw)


def seal(
    credentials: CmsCredentials,
    key: Secret[bytes],
    *,
    connection_id: UUID,
    user_id: UUID,
) -> tuple[bytes, bytes]:
    """Encrypt a username and NT hash for one connection; returns (nonce, ciphertext)."""
    nonce = secrets.token_bytes(NONCE_BYTES)
    plaintext = json.dumps(
        {
            "u": credentials.username.get_secret_value(),
            "h": credentials.nt_hash.get_secret_value(),
        },
        separators=(",", ":"),
    ).encode()
    ciphertext = _aes(key).encrypt(
        nonce, plaintext, _associated_data(connection_id, user_id)
    )
    return nonce, ciphertext


def unseal(
    nonce: bytes,
    ciphertext: bytes,
    key: Secret[bytes],
    *,
    connection_id: UUID,
    user_id: UUID,
) -> CmsCredentials:
    """Decrypt an entry sealed for this connection. Raises `VaultKeyMismatch`."""
    try:
        plaintext = _aes(key).decrypt(
            nonce, ciphertext, _associated_data(connection_id, user_id)
        )
    except InvalidTag:
        raise VaultKeyMismatch(
            "The key doesn't open this connection's vault entry."
        ) from None
    values = json.loads(plaintext)
    return CmsCredentials(username=Secret(values["u"]), nt_hash=Secret(values["h"]))


class NtHashVault:
    """Connections and their encrypted credentials in Postgres.

    The login page's `ConnectionVault` (T053). Also the API of the hosted user
    context (T056: `open`, `invalidate_user`) and of disconnect and delete (T057:
    `delete_connection`, `delete_user`, `user_id_for`, used by
    `giu_cms_mcp.auth.disconnect`).
    """

    def __init__(
        self,
        engine: Engine,
        hasher: KeyedHasher,
        *,
        clock: Clock = time.time,
    ) -> None:
        self._engine = engine
        self._hasher = hasher
        self._clock = clock

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), UTC)

    # Sign-in (T053)

    async def create_connection(
        self, student: SignedInStudent, connection_key: Secret[bytes]
    ) -> ConnectionGrant:
        """Store the student's username and NT hash as a new connection.

        The user is found by the keyed hash of the username, or created. The key is
        used to encrypt and returned in the grant; it is not stored. The student's
        grade access is set from this sign-in's box, and turning it off deletes
        their cached grades (T093).
        """
        if len(connection_key.get_secret_value()) != CONNECTION_KEY_BYTES:
            raise ValueError(
                f"The connection key must be {CONNECTION_KEY_BYTES} bytes."
            )
        username_key = self._hasher.username_key(student.username)
        credentials = CmsCredentials(student.username, student.nt_hash)

        def store() -> ConnectionGrant:
            now = self._now()
            connection_id = uuid4()
            with self._engine.begin() as connection:
                user_id: UUID = connection.execute(
                    pg_insert(users)
                    .values(
                        id=uuid4(),
                        username_key=username_key,
                        created_at=now,
                        last_seen_at=now,
                    )
                    .on_conflict_do_update(
                        index_elements=[users.c.username_key],
                        set_={"last_seen_at": now},
                    )
                    .returning(users.c.id)
                ).scalar_one()
                # The latest sign-in decides (T093 Q1); off clears cached grades.
                set_grade_access(connection, user_id, on=student.grade_access, now=now)
                # The password works: clear the 401 flags a CMS or portal 401 set.
                record_sign_in(connection, user_id, now)
                nonce, ciphertext = seal(
                    credentials,
                    connection_key,
                    connection_id=connection_id,
                    user_id=user_id,
                )
                connection.execute(
                    connections.insert().values(
                        id=connection_id,
                        user_id=user_id,
                        client_id=student.client_id,
                        created_at=now,
                        last_used_at=now,
                        status=ConnectionStatus.ACTIVE,
                    )
                )
                connection.execute(
                    vault_entries.insert().values(
                        connection_id=connection_id,
                        ciphertext=ciphertext,
                        nonce=nonce,
                        version=VAULT_VERSION,
                        created_at=now,
                    )
                )
            return ConnectionGrant(connection_id, user_id, connection_key)

        grant = await asyncio.to_thread(store)
        logger.info("vault_connection_created", extra={"client_id": student.client_id})
        # After the new connection exists, so the student's user is kept.
        try:
            await asyncio.to_thread(self._delete_unused)
        except SQLAlchemyError:
            logger.warning("vault_cleanup_failed", exc_info=True)
        return grant

    async def discard_connection(self, grant: ConnectionGrant) -> None:
        """Delete a connection the authorization couldn't be completed for."""
        await self.delete_connection(grant.connection_id)

    # Requests (T056)

    async def open(
        self, connection_id: UUID, connection_key: Secret[bytes]
    ) -> CmsCredentials:
        """The username and NT hash of a connection, decrypted with its key.

        The key comes from the request's access token
        (`GiuAccessToken.connection_key`). Raises `VaultEntryNotFound` (unknown,
        revoked or deleted connection), `ConnectionInvalid` (the password changed:
        sign in again) or `VaultKeyMismatch` (not this connection's key).
        """

        def load() -> tuple[CmsCredentials, bool]:
            with self._engine.connect() as connection:
                row = connection.execute(
                    select(
                        connections.c.user_id,
                        connections.c.status,
                        connections.c.last_used_at,
                        vault_entries.c.nonce,
                        vault_entries.c.ciphertext,
                        vault_entries.c.version,
                    )
                    .select_from(connections)
                    .outerjoin(
                        vault_entries,
                        vault_entries.c.connection_id == connections.c.id,
                    )
                    .where(connections.c.id == connection_id)
                ).one_or_none()
            if row is None or row.status == ConnectionStatus.REVOKED:
                raise VaultEntryNotFound("The connection doesn't exist or was revoked.")
            if row.status == ConnectionStatus.INVALID:
                raise ConnectionInvalid(
                    "The university password changed; sign in again."
                )
            if row.ciphertext is None:
                raise VaultEntryNotFound("The connection has no vault entry.")
            if row.version != VAULT_VERSION:
                raise VaultError(f"Unknown vault entry version {row.version}.")
            credentials = unseal(
                row.nonce,
                row.ciphertext,
                connection_key,
                connection_id=connection_id,
                user_id=row.user_id,
            )
            stale = self._now() - row.last_used_at >= LAST_USED_RESOLUTION
            return credentials, stale

        credentials, stale = await asyncio.to_thread(load)
        if stale:
            await asyncio.to_thread(self._touch, connection_id)
        return credentials

    def _touch(self, connection_id: UUID) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                update(connections)
                .where(connections.c.id == connection_id)
                .values(last_used_at=self._now())
            )

    async def invalidate_user(self, user_id: UUID) -> int:
        """The CMS rejected the user's password (first 401): end all their connections.

        Every active connection of the user becomes `invalid` and its vault entry is
        deleted, so no stale credential is tried again (D04). Returns how many
        connections were invalidated.
        """

        def store() -> int:
            with self._engine.begin() as connection:
                ids = (
                    connection.execute(
                        update(connections)
                        .where(
                            connections.c.user_id == user_id,
                            connections.c.status == ConnectionStatus.ACTIVE,
                        )
                        .values(status=ConnectionStatus.INVALID)
                        .returning(connections.c.id)
                    )
                    .scalars()
                    .all()
                )
                if ids:
                    connection.execute(
                        delete(vault_entries).where(
                            vault_entries.c.connection_id.in_(ids)
                        )
                    )
                # D18 decision 2.3: the notifications copy goes in the same
                # transaction, and notifications become `auth_stopped`.
                stop_after_auth_failure(connection, user_id, Upstream.CMS, self._now())
                return len(ids)

        count = await asyncio.to_thread(store)
        logger.warning("vault_user_invalidated", extra={"connections": count})
        return count

    async def portal_refused(self, user_id: UUID) -> None:
        """The portal rejected the user's password (401): record it, delete the
        notifications copy and mark notifications `auth_stopped` (D18 decision 2.3).

        The connections stay: the same hash may still work on the CMS (T088).
        """

        def store() -> None:
            with self._engine.begin() as connection:
                stop_after_auth_failure(
                    connection, user_id, Upstream.PORTAL, self._now()
                )

        await asyncio.to_thread(store)

    # Disconnect and delete (T057)

    async def revoke_connection(self, connection_id: UUID) -> None:
        """Mark a connection `revoked` and delete its vault entry, keeping its row.

        The row is deleted later, with its user if it was the last one, by
        `delete_unused`. The web process deletes revoked connections at once
        instead (`giu_cms_mcp.auth.disconnect.Disconnector`, T057).
        """

        def store() -> None:
            with self._engine.begin() as connection:
                connection.execute(
                    update(connections)
                    .where(connections.c.id == connection_id)
                    .values(status=ConnectionStatus.REVOKED)
                )
                connection.execute(
                    delete(vault_entries).where(
                        vault_entries.c.connection_id == connection_id
                    )
                )

        await asyncio.to_thread(store)
        logger.info("vault_connection_revoked")

    async def delete_connection(self, connection_id: UUID) -> UUID | None:
        """Delete a connection now, with its entry and tokens.

        If it was the user's last connection, the user is deleted too, with all
        their per-user rows (P07 R16). Returns the connection's user ID, or `None`
        if the connection didn't exist.
        """

        def store() -> UUID | None:
            with self._engine.begin() as connection:
                user_id: UUID | None = connection.execute(
                    delete(connections)
                    .where(connections.c.id == connection_id)
                    .returning(connections.c.user_id)
                ).scalar_one_or_none()
            if user_id is not None:
                self._delete_user_if_unused(user_id)
            return user_id

        return await asyncio.to_thread(store)

    async def delete_user(self, user_id: UUID) -> bool:
        """Delete a user with all their connections, entries and tokens.

        Per-user rows of later tasks reference `users` with `ON DELETE CASCADE`.
        Returns whether the user existed.
        """

        def store() -> bool:
            with self._engine.begin() as connection:
                return (
                    connection.execute(delete(users).where(users.c.id == user_id))
                ).rowcount > 0

        deleted = await asyncio.to_thread(store)
        logger.info("vault_user_deleted")
        return deleted

    async def user_id_for(self, username: Secret[str]) -> UUID | None:
        """The user ID of a username, by its keyed hash, or `None` if it has none."""
        username_key = self._hasher.username_key(username)

        def query() -> UUID | None:
            with self._engine.connect() as connection:
                user_id: UUID | None = connection.execute(
                    select(users.c.id).where(users.c.username_key == username_key)
                ).scalar_one_or_none()
                return user_id

        return await asyncio.to_thread(query)

    # Retention

    async def delete_unused(self) -> int:
        """Delete connections unused for 90 days, and revoked or invalid ones whose
        tokens have all expired or been revoked; then their users if they have no
        connection left. Returns how many connections were deleted.

        Also runs at each sign-in.
        """
        return await asyncio.to_thread(self._delete_unused)

    def _delete_unused(self) -> int:
        return delete_unused_connections(
            self._engine, self._now(), UNUSED_CONNECTION_LIFETIME
        )

    def _delete_user_if_unused(self, user_id: UUID) -> None:
        delete_user_if_unused(self._engine, user_id)
