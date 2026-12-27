"""The OAuth 2.1 authorization server of hosted mode (T052, P07, D04).

The `mcp` SDK serves the endpoints (`/authorize`, `/token`, `/register`, `/revoke`
and the authorization server metadata) and checks the protocol: PKCE (S256),
exact redirect URIs, client authentication and scopes. `GiuOAuthProvider` is the
storage and policy behind them:

- Clients register dynamically; their metadata is in `oauth_clients`. A
  confidential client's secret is returned once, in the registration response,
  and only its SHA-256 is stored (`hash_client_secret`). `get_client` returns
  clients without a secret, so `/token` and `/revoke` authenticate clients with
  `giu_cms_mcp.auth.client_auth`, which compares hashes, instead of the SDK's
  `ClientAuthenticator`.
- `/authorize` doesn't sign anyone in. It keeps the validated request in memory
  and redirects the browser to the login page (`LOGIN_PATH`, T053). Once the
  student has signed in, the login page calls `complete_authorization` with the
  connection it created (`ConnectionGrant`), which issues the authorization code
  and returns the redirect back to the client; or `deny_authorization`.
- Codes last 5 minutes and work once. Access tokens last 1 hour, refresh tokens
  90 days. Each refresh rotates both: the old refresh token stops working and the
  new one lasts 90 days again, so a connection expires after 90 days unused.
- Codes and tokens carry the per-connection vault key (D04): the token string is
  a random secret followed by the key. Only the SHA-256 hash of the token is
  stored (`oauth_tokens`), never the token or the key, so the database alone
  can't decrypt the vault. An access token returns the key as
  `GiuAccessToken.connection_key` (for T056).
- Reusing a code or a rotated refresh token, or revoking any token, revokes every
  token of the connection; `on_connection_revoked` is then called, which deletes
  the connection in the web process (`giu_cms_mcp.auth.disconnect`, T057).
"""

import asyncio
import base64
import binascii
import hashlib
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl, ConfigDict, Field
from sqlalchemy import Engine, Row, delete, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.oauth import oauth_clients, oauth_tokens

logger = logging.getLogger(__name__)

SCOPE = "cms:read"
"""The only scope: read the student's CMS content through the tools."""

LOGIN_PATH = "/login"
"""Where `/authorize` sends the browser, with `?request=<id>` (the login page, T053)."""

AUTHORIZATION_CODE_LIFETIME = 5 * 60
ACCESS_TOKEN_LIFETIME = 60 * 60
REFRESH_TOKEN_LIFETIME = 90 * 24 * 60 * 60
PENDING_AUTHORIZATION_LIFETIME = 10 * 60
"""How long the student has to sign in on the login page."""
MAX_PENDING_AUTHORIZATIONS = 1000
MAX_CLIENT_NAMES = 1000

CONNECTION_KEY_BYTES = 32
_SECRET_BYTES = 32
_ENCODED_LENGTH = 86  # base64url of 64 bytes, without padding
_BASE64URL = re.compile(rf"[A-Za-z0-9_-]{{{_ENCODED_LENGTH}}}")

Clock = Callable[[], float]
ConnectionRevokedHook = Callable[[UUID], Awaitable[None]]


class TokenKind(StrEnum):
    AUTH_CODE = "auth_code"
    ACCESS = "access"
    REFRESH = "refresh"


_PREFIXES = {
    TokenKind.AUTH_CODE: "giu_ac_",
    TokenKind.ACCESS: "giu_at_",
    TokenKind.REFRESH: "giu_rt_",
}


def new_connection_key() -> Secret[bytes]:
    """A random per-connection vault key, for the login page to encrypt with (T053, T054)."""
    return Secret(secrets.token_bytes(CONNECTION_KEY_BYTES))


@dataclass(frozen=True)
class ConnectionGrant:
    """What the login page hands over once the student has signed in (T053).

    `connection_key` encrypts the connection's vault entry; it goes into the
    tokens and is not stored.
    """

    connection_id: UUID
    user_id: UUID
    connection_key: Secret[bytes]


@dataclass(frozen=True)
class PendingAuthorization:
    """A validated `/authorize` request waiting for the student to sign in."""

    request_id: str
    client_id: str
    client_name: str | None
    scopes: list[str]
    resource: str
    code_challenge: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    state: str | None
    expires_at: float


class GiuAuthorizationCode(AuthorizationCode):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    connection_id: UUID
    user_id: UUID
    connection_key: Secret[bytes] = Field(exclude=True, repr=False)


class GiuRefreshToken(RefreshToken):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    connection_id: UUID
    user_id: UUID
    connection_key: Secret[bytes] = Field(exclude=True, repr=False)


class GiuAccessToken(AccessToken):
    """An access token of this server; `subject` is the user ID.

    `connection_key` decrypts the connection's vault entry (T056).
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    connection_id: UUID
    connection_key: Secret[bytes] = Field(exclude=True, repr=False)


def _encode(kind: TokenKind, key: bytes) -> str:
    raw = secrets.token_bytes(_SECRET_BYTES) + key
    return _PREFIXES[kind] + base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(kind: TokenKind, token: str) -> bytes | None:
    """The connection key inside a token of `kind`, or None if it isn't one."""
    prefix = _PREFIXES[kind]
    if not token.startswith(prefix):
        return None
    body = token[len(prefix) :]
    if not _BASE64URL.fullmatch(body):
        return None
    try:
        raw = base64.urlsafe_b64decode(body + "==")
    except (binascii.Error, ValueError):
        return None
    if len(raw) != _SECRET_BYTES + CONNECTION_KEY_BYTES:
        return None
    return raw[_SECRET_BYTES:]


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def hash_client_secret(secret: str) -> bytes:
    """The stored form of a client secret: its SHA-256.

    The SDK issues 32 random bytes as the secret, so an unkeyed hash can't be
    reversed by guessing, as for tokens; migration 0009 computes the same hash in
    SQL. The secret is UTF-8 encoded, like the SDK does before comparing.
    """
    return hashlib.sha256(secret.encode()).digest()


@dataclass(frozen=True)
class StoredClient:
    """A registered client and the hash of its secret (None for a public client)."""

    info: OAuthClientInformationFull
    secret_hash: bytes | None


def _datetime(timestamp: float) -> datetime:
    """Whole seconds, so a stored expiry is never later than the time it came from."""
    return datetime.fromtimestamp(int(timestamp), UTC)


class GiuOAuthProvider(
    OAuthAuthorizationServerProvider[
        GiuAuthorizationCode, GiuRefreshToken, GiuAccessToken
    ]
):
    """Clients, codes and tokens in Postgres; sign-in delegated to the login page."""

    def __init__(
        self,
        engine: Engine,
        *,
        public_url: str,
        resource_url: str,
        clock: Clock = time.time,
        on_connection_revoked: ConnectionRevokedHook | None = None,
    ) -> None:
        self._engine = engine
        self._login_url = f"{public_url}{LOGIN_PATH}"
        self._resource_url = resource_url
        self._clock = clock
        self._on_connection_revoked = on_connection_revoked
        self._pending: dict[str, PendingAuthorization] = {}
        self._client_names: dict[str, str | None] = {}

    # Clients

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """The registered client, without its secret (only the hash is stored)."""
        stored = await self.load_client(client_id)
        return None if stored is None else stored.info

    async def load_client(self, client_id: str) -> StoredClient | None:
        """The registered client and its secret hash, to authenticate it."""

        def query() -> Row[Any, Any] | None:
            with self._engine.connect() as connection:
                return connection.execute(
                    select(
                        oauth_clients.c.metadata, oauth_clients.c.client_secret_hash
                    ).where(oauth_clients.c.client_id == client_id)
                ).one_or_none()

        row = await asyncio.to_thread(query)
        if row is None:
            return None
        return StoredClient(
            info=OAuthClientInformationFull.model_validate(row.metadata),
            secret_hash=row.client_secret_hash,
        )

    async def current_client_name(self) -> str | None:
        """The name the app that sent this request registered with (T149). It is kept in
        memory: a registration never changes. `None` if it can't be read, so a tool
        answers as it does for an unknown app."""
        token = get_access_token()
        if token is None:
            return None
        if token.client_id not in self._client_names:
            try:
                client = await self.get_client(token.client_id)
            except SQLAlchemyError as error:
                logger.warning(
                    "client_name_unread", extra={"error_type": type(error).__name__}
                )
                return None
            if len(self._client_names) >= MAX_CLIENT_NAMES:
                self._client_names.clear()
            name = client.client_name if client is not None else None
            self._client_names[token.client_id] = name
        return self._client_names[token.client_id]

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Store the client; its secret only as a hash.

        `client_info` is what the SDK returns to the client afterwards, with the
        plain secret, so it is not changed.
        """
        assert client_info.client_id is not None
        secret = client_info.client_secret
        values = {
            "client_id": client_info.client_id,
            "metadata": client_info.model_dump(
                mode="json", exclude_none=True, exclude={"client_secret"}
            ),
            "client_secret_hash": None
            if secret is None
            else hash_client_secret(secret),
            "created_at": _datetime(self._clock()),
        }

        def store() -> None:
            with self._engine.begin() as connection:
                connection.execute(insert(oauth_clients).values(values))

        await asyncio.to_thread(store)
        logger.info("oauth_client_registered", extra={"client_id": values["client_id"]})

    # Authorization: /authorize -> login page -> complete_authorization

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        resource = (params.resource or self._resource_url).rstrip("/")
        if resource != self._resource_url:
            raise AuthorizeError(
                "invalid_target", "Tokens are only issued for this MCP server."
            )
        now = self._clock()
        self._drop_expired_pending(now)
        if len(self._pending) >= MAX_PENDING_AUTHORIZATIONS:
            logger.warning("oauth_too_many_pending_authorizations")
            raise AuthorizeError(
                "temporarily_unavailable", "Too many sign-ins in progress."
            )
        assert client.client_id is not None
        request_id = secrets.token_urlsafe(32)
        self._pending[request_id] = PendingAuthorization(
            request_id=request_id,
            client_id=client.client_id,
            client_name=client.client_name,
            scopes=params.scopes or [SCOPE],
            resource=resource,
            code_challenge=params.code_challenge,
            redirect_uri=str(params.redirect_uri),
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            state=params.state,
            expires_at=now + PENDING_AUTHORIZATION_LIFETIME,
        )
        logger.info(
            "oauth_authorization_started", extra={"client_id": client.client_id}
        )
        return f"{self._login_url}?{urlencode({'request': request_id})}"

    def pending_authorization(self, request_id: str) -> PendingAuthorization | None:
        """The waiting `/authorize` request, for the login page to show (T053)."""
        pending = self._pending.get(request_id)
        if pending is None or pending.expires_at <= self._clock():
            return None
        return pending

    async def complete_authorization(
        self, request_id: str, grant: ConnectionGrant
    ) -> str:
        """Issue the authorization code for a signed-in student (T053).

        Returns the URL to redirect the browser to: the client's redirect URI with
        the code and state. Raises `LookupError` if the request is unknown or has
        expired (the student starts again from the client).
        """
        pending = self._take_pending(request_id)
        key = grant.connection_key.get_secret_value()
        if len(key) != CONNECTION_KEY_BYTES:
            raise ValueError(
                f"The connection key must be {CONNECTION_KEY_BYTES} bytes."
            )
        now = self._clock()
        code = _encode(TokenKind.AUTH_CODE, key)
        values = {
            "token_hash": _hash(code),
            "kind": TokenKind.AUTH_CODE.value,
            "client_id": pending.client_id,
            "connection_id": grant.connection_id,
            "user_id": grant.user_id,
            "scopes": pending.scopes,
            "resource": pending.resource,
            "code_challenge": pending.code_challenge,
            "redirect_uri": pending.redirect_uri,
            "redirect_uri_provided_explicitly": pending.redirect_uri_provided_explicitly,
            "created_at": _datetime(now),
            "expires_at": _datetime(now + AUTHORIZATION_CODE_LIFETIME),
        }

        def store() -> None:
            with self._engine.begin() as connection:
                connection.execute(insert(oauth_tokens).values(values))

        await asyncio.to_thread(store)
        logger.info("oauth_code_issued", extra={"client_id": pending.client_id})
        return construct_redirect_uri(
            pending.redirect_uri, code=code, state=pending.state
        )

    def deny_authorization(self, request_id: str) -> str:
        """The redirect back to the client when the student cancels (T053).

        Raises `LookupError` if the request is unknown or has expired.
        """
        pending = self._take_pending(request_id)
        logger.info(
            "oauth_authorization_denied", extra={"client_id": pending.client_id}
        )
        return construct_redirect_uri(
            pending.redirect_uri, error="access_denied", state=pending.state
        )

    def _take_pending(self, request_id: str) -> PendingAuthorization:
        pending = self._pending.pop(request_id, None)
        if pending is None or pending.expires_at <= self._clock():
            raise LookupError("The sign-in request is unknown or has expired.")
        return pending

    def _drop_expired_pending(self, now: float) -> None:
        for request_id in [r for r, p in self._pending.items() if p.expires_at <= now]:
            del self._pending[request_id]

    # Codes and tokens

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> GiuAuthorizationCode | None:
        loaded = await self._load(TokenKind.AUTH_CODE, authorization_code)
        if loaded is None:
            return None
        row, key = loaded
        if row.client_id != client.client_id:
            return None
        if row.revoked_at is not None:
            # A code used twice may have been stolen: RFC 6749 section 4.1.2.
            await self._revoke_after_reuse(
                "oauth_code_reused", row.client_id, row.connection_id
            )
            return None
        if row.expires_at.timestamp() <= self._clock():
            return None
        return GiuAuthorizationCode(
            code=authorization_code,
            scopes=row.scopes,
            expires_at=row.expires_at.timestamp(),
            client_id=row.client_id,
            code_challenge=row.code_challenge,
            redirect_uri=AnyUrl(row.redirect_uri),
            redirect_uri_provided_explicitly=row.redirect_uri_provided_explicitly,
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            user_id=row.user_id,
            connection_key=Secret(key),
        )

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: GiuAuthorizationCode,
    ) -> OAuthToken:
        tokens = await self._rotate(
            authorization_code.code,
            client_id=authorization_code.client_id,
            connection_id=authorization_code.connection_id,
            user_id=authorization_code.user_id,
            scopes=authorization_code.scopes,
            resource=authorization_code.resource or self._resource_url,
            key=authorization_code.connection_key.get_secret_value(),
        )
        logger.info("oauth_tokens_issued", extra={"client_id": client.client_id})
        await asyncio.to_thread(self._delete_expired)
        return tokens

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> GiuRefreshToken | None:
        loaded = await self._load(TokenKind.REFRESH, refresh_token)
        if loaded is None:
            return None
        row, key = loaded
        if row.client_id != client.client_id:
            return None
        if row.revoked_at is not None:
            # A rotated refresh token used again: either the client or an
            # attacker holds a stolen copy, so the connection ends (RFC 9700
            # section 4.14.2).
            await self._revoke_after_reuse(
                "oauth_refresh_token_reused", row.client_id, row.connection_id
            )
            return None
        if row.expires_at.timestamp() <= self._clock():
            return None
        return GiuRefreshToken(
            token=refresh_token,
            client_id=row.client_id,
            scopes=row.scopes,
            expires_at=int(row.expires_at.timestamp()),
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            user_id=row.user_id,
            connection_key=Secret(key),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: GiuRefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        tokens = await self._rotate(
            refresh_token.token,
            client_id=refresh_token.client_id,
            connection_id=refresh_token.connection_id,
            user_id=refresh_token.user_id,
            scopes=scopes,
            resource=refresh_token.resource or self._resource_url,
            key=refresh_token.connection_key.get_secret_value(),
        )
        logger.info("oauth_tokens_refreshed", extra={"client_id": client.client_id})
        return tokens

    async def load_access_token(self, token: str) -> GiuAccessToken | None:
        loaded = await self._load(TokenKind.ACCESS, token)
        if loaded is None:
            return None
        row, key = loaded
        if row.revoked_at is not None or row.expires_at.timestamp() <= self._clock():
            return None
        return GiuAccessToken(
            token=token,
            client_id=row.client_id,
            scopes=row.scopes,
            expires_at=int(row.expires_at.timestamp()),
            resource=row.resource,
            subject=str(row.user_id),
            connection_id=row.connection_id,
            connection_key=Secret(key),
        )

    async def revoke_token(self, token: GiuAccessToken | GiuRefreshToken) -> None:
        """Revocation (`/revoke`) disconnects: every token of the connection stops working."""
        await self.revoke_connection(token.connection_id)

    async def revoke_connection(self, connection_id: UUID) -> None:
        """Revoke every code and token of a connection, then call `on_connection_revoked`.

        For disconnect and logout too (T057).
        """
        await asyncio.to_thread(self._revoke_tokens, connection_id)
        await self._connection_revoked(connection_id)

    async def _revoke_after_reuse(
        self, event: str, client_id: str, connection_id: UUID
    ) -> None:
        """A spent code or refresh token came back: end its connection.

        Once the connection is revoked, all its tokens are spent and would come
        back here too, so this does something only while the connection is live.
        """
        if await asyncio.to_thread(self._revoke_tokens, connection_id):
            logger.warning(event, extra={"client_id": client_id})
            await self._connection_revoked(connection_id)

    async def _connection_revoked(self, connection_id: UUID) -> None:
        logger.info("oauth_connection_revoked")
        if self._on_connection_revoked is not None:
            await self._on_connection_revoked(connection_id)

    def _revoke_tokens(self, connection_id: UUID) -> int:
        """Revoke the connection's live codes and tokens; returns how many there were."""
        with self._engine.begin() as connection:
            result = connection.execute(
                update(oauth_tokens)
                .where(
                    oauth_tokens.c.connection_id == connection_id,
                    oauth_tokens.c.revoked_at.is_(None),
                    oauth_tokens.c.expires_at > _datetime(self._clock()),
                )
                .values(revoked_at=_datetime(self._clock()))
            )
            return result.rowcount

    # Storage

    async def _load(self, kind: TokenKind, token: str) -> tuple[Row[Any], bytes] | None:
        """The stored row of a code or token, and the key it carries."""
        key = _decode(kind, token)
        if key is None:
            return None
        token_hash = _hash(token)

        def query() -> Row[Any] | None:
            with self._engine.connect() as connection:
                return connection.execute(
                    select(oauth_tokens).where(
                        oauth_tokens.c.token_hash == token_hash,
                        oauth_tokens.c.kind == kind.value,
                    )
                ).one_or_none()

        row = await asyncio.to_thread(query)
        return None if row is None else (row, key)

    async def _rotate(
        self,
        used: str,
        *,
        client_id: str,
        connection_id: UUID,
        user_id: UUID,
        scopes: list[str],
        resource: str,
        key: bytes,
    ) -> OAuthToken:
        """Spend a code or refresh token and issue a new access and refresh token.

        Spending is atomic, so of two concurrent requests with the same code or
        refresh token only one gets tokens. The connection's earlier access tokens
        are revoked.
        """
        now = self._clock()
        access_token = _encode(TokenKind.ACCESS, key)
        refresh_token = _encode(TokenKind.REFRESH, key)
        common = {
            "client_id": client_id,
            "connection_id": connection_id,
            "user_id": user_id,
            "scopes": scopes,
            "resource": resource,
            "created_at": _datetime(now),
        }

        def store() -> bool:
            with self._engine.begin() as connection:
                spent = connection.execute(
                    update(oauth_tokens)
                    .where(
                        oauth_tokens.c.token_hash == _hash(used),
                        oauth_tokens.c.revoked_at.is_(None),
                    )
                    .values(revoked_at=_datetime(now))
                    .returning(oauth_tokens.c.token_hash)
                ).one_or_none()
                if spent is None:
                    return False
                connection.execute(
                    update(oauth_tokens)
                    .where(
                        oauth_tokens.c.connection_id == connection_id,
                        oauth_tokens.c.kind == TokenKind.ACCESS.value,
                        oauth_tokens.c.revoked_at.is_(None),
                    )
                    .values(revoked_at=_datetime(now))
                )
                connection.execute(
                    insert(oauth_tokens),
                    [
                        {
                            **common,
                            "token_hash": _hash(access_token),
                            "kind": TokenKind.ACCESS.value,
                            "expires_at": _datetime(now + ACCESS_TOKEN_LIFETIME),
                        },
                        {
                            **common,
                            "token_hash": _hash(refresh_token),
                            "kind": TokenKind.REFRESH.value,
                            "expires_at": _datetime(now + REFRESH_TOKEN_LIFETIME),
                        },
                    ],
                )
                return True

        if not await asyncio.to_thread(store):
            raise TokenError("invalid_grant", "The grant has already been used.")
        return OAuthToken(
            access_token=access_token,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_LIFETIME,
            scope=" ".join(scopes),
            refresh_token=refresh_token,
        )

    def _delete_expired(self) -> None:
        """Expired codes and tokens are kept no longer (data-model retention)."""
        with self._engine.begin() as connection:
            connection.execute(
                delete(oauth_tokens).where(
                    oauth_tokens.c.expires_at <= _datetime(self._clock())
                )
            )
