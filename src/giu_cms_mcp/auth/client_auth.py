"""Client authentication at `/token` and `/revoke` against hashed client secrets.

The MCP SDK's `ClientAuthenticator` compares the presented secret with the plain
secret that `get_client` returns. `GiuOAuthProvider` stores only the secret's
SHA-256 (`hash_client_secret`), so `HashedSecretClientAuthenticator` follows the
SDK's rules but compares the hash of the presented secret with the stored hash,
in constant time. The SDK builds its authenticator inside `create_auth_routes`
with no way to pass another, so `replace_client_authenticator` rebuilds the
`/token` and `/revoke` routes of the app with this one, wrapped like the SDK's.
"""

from __future__ import annotations

import base64
import hmac
import time
from urllib.parse import unquote

from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import (
    AuthenticationError,
    ClientAuthenticator,
)
from mcp.server.auth.routes import REVOCATION_PATH, TOKEN_PATH
from mcp.server.transport_security import (
    DEFAULT_MAX_REQUEST_BODY_SIZE,
    RequestBodyLimitMiddleware,
)
from mcp.shared.auth import OAuthClientInformationFull
from mcp.shared.inbound import MCP_PROTOCOL_VERSION_HEADER
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.routing import Route, request_response
from starlette.types import ASGIApp

from giu_cms_mcp.auth.oauth import GiuOAuthProvider, hash_client_secret


class HashedSecretClientAuthenticator(ClientAuthenticator):
    """The SDK's client authentication, checking the secret against its hash."""

    def __init__(self, provider: GiuOAuthProvider) -> None:
        super().__init__(provider)
        self._giu_provider = provider

    async def authenticate_request(
        self, request: Request
    ) -> OAuthClientInformationFull:
        form_data = await request.form()
        auth_header = request.headers.get("Authorization", "")
        client_id = form_data.get("client_id")
        # The id may be only in the Basic header (RFC 6749 §2.3.1).
        if not client_id and auth_header.startswith("Basic "):
            client_id, _ = _decode_basic_credentials(auth_header)
        if not client_id:
            raise AuthenticationError("Missing client_id")

        stored = await self._giu_provider.load_client(str(client_id))
        if stored is None:
            raise AuthenticationError("Invalid client_id")
        client = stored.info
        method = client.token_endpoint_auth_method

        presented: str | None = None
        if method == "client_secret_basic":
            if not auth_header.startswith("Basic "):
                raise AuthenticationError(
                    "Missing or invalid Basic authentication in Authorization header"
                )
            basic_client_id, presented = _decode_basic_credentials(auth_header)
            if basic_client_id != client_id:
                raise AuthenticationError("Client ID mismatch in Basic auth")
        elif method == "client_secret_post":
            raw = form_data.get("client_secret")
            if isinstance(raw, str):
                presented = raw
        elif method != "none":
            raise AuthenticationError(f"Unsupported auth method: {method}")

        # Like the SDK: a secret-based client without a stored secret fails closed.
        if method != "none" and not stored.secret_hash:
            raise AuthenticationError(
                "Client is registered for secret-based authentication"
                " but has no stored secret"
            )

        if stored.secret_hash:
            if not presented:
                raise AuthenticationError("Client secret is required")
            if not hmac.compare_digest(
                stored.secret_hash, hash_client_secret(presented)
            ):
                raise AuthenticationError("Invalid client_secret")
            expires_at = client.client_secret_expires_at
            if expires_at and expires_at < int(time.time()):
                raise AuthenticationError("Client secret has expired")

        return client


def _decode_basic_credentials(auth_header: str) -> tuple[str, str]:
    """Decode `Basic base64(id:secret)`, URL-decoding both parts (RFC 6749 §2.3.1)."""
    try:
        decoded = base64.b64decode(auth_header.removeprefix("Basic ")).decode("utf-8")
        client_id, client_secret = decoded.split(":", 1)
    except ValueError as exc:
        raise AuthenticationError("Invalid Basic authentication header") from exc
    return unquote(client_id), unquote(client_secret)


def _wrap(app: ASGIApp) -> ASGIApp:
    """The SDK's wrapping of `/token` and `/revoke`: CORS outside a body limit."""
    return CORSMiddleware(
        app=RequestBodyLimitMiddleware(app, DEFAULT_MAX_REQUEST_BODY_SIZE),
        allow_origins="*",
        allow_methods=["POST", "OPTIONS"],
        allow_headers=[MCP_PROTOCOL_VERSION_HEADER],
    )


def replace_client_authenticator(app: Starlette, provider: GiuOAuthProvider) -> None:
    """Serve `/token` and `/revoke` with `HashedSecretClientAuthenticator`.

    Raises if the app doesn't have exactly one of each route, so an SDK change
    can't silently leave the SDK's authenticator (which rejects every hashed
    client) or none in place.
    """
    authenticator = HashedSecretClientAuthenticator(provider)
    handlers = {
        TOKEN_PATH: TokenHandler(provider, authenticator).handle,
        REVOCATION_PATH: RevocationHandler(provider, authenticator).handle,
    }
    routes = app.router.routes
    for path, handle in handlers.items():
        found = [
            index
            for index, route in enumerate(routes)
            if isinstance(route, Route) and route.path == path
        ]
        if len(found) != 1:
            raise RuntimeError(f"expected one {path} route, found {len(found)}")
        routes[found[0]] = Route(
            path,
            endpoint=_wrap(request_response(handle)),
            methods=["POST", "OPTIONS"],
        )
