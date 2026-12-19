"""Hosted mode: `mcp-giu web` serves the MCP server over Streamable HTTP at `/mcp`.

The server is the same one as in dev mode (`create_server`), with the same tools.
What differs is who the caller is: every request to `/mcp` must carry a bearer
token (`Authorization: Bearer ...`) that the token verifier accepts, and the
caller's user ID is the token's subject. A request without a valid token gets
HTTP 401 before any MCP message is read, with a `WWW-Authenticate` header that
points at the protected-resource metadata
(`/.well-known/oauth-protected-resource/mcp`).

The tokens come from the OAuth 2.1 authorization server at `PUBLIC_URL` itself
(`giu_cms_mcp.auth.oauth`, T052): `/register`, `/authorize`, `/token` and
`/revoke`. `/authorize` hands the browser to the login page at `/login`, which
arrives with T053; until then `/login` answers 503, so no token is issued. The
CMS credentials come from `NoCredentialVault`, which has none, until the vault
(T054, T056).

The server's settings come from `WEB_HOST`, `WEB_PORT` and `PUBLIC_URL`
(docs/engineering/dev-setup.md#environment-variables).
"""

import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import uvicorn
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import OAuthAuthorizationServerProvider, TokenVerifier
from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from giu_cms_mcp.auth.oauth import LOGIN_PATH, SCOPE, GiuOAuthProvider
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, load_settings
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.store.db import create_engine

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_PUBLIC_URL = "http://localhost:8000"

_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")
_LOOPBACK_HOSTS = ["localhost:*", "127.0.0.1:*", "[::1]:*"]
_LOOPBACK_ORIGINS = ["http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"]


@dataclass(frozen=True)
class WebSettings:
    """Where the web process listens, and the public URL clients reach it at."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    public_url: str = DEFAULT_PUBLIC_URL
    """Scheme, host and port only, without a trailing slash: `https://mcp.example.com`."""

    @property
    def resource_url(self) -> str:
        """The URL of the MCP endpoint: the OAuth protected resource (RFC 9728)."""
        return f"{self.public_url}{MCP_PATH}"


def load_web_settings(environ: Mapping[str, str] | None = None) -> WebSettings:
    """Read `WEB_HOST`, `WEB_PORT` and `PUBLIC_URL` (default: the process environment).

    An empty variable counts as unset. Raises `ConfigError` naming an invalid variable.
    """
    env = os.environ if environ is None else environ
    host = env.get("WEB_HOST") or DEFAULT_HOST
    port = _parse_port(env.get("WEB_PORT"))
    public_url = _parse_public_url(env.get("PUBLIC_URL"))
    return WebSettings(host=host, port=port, public_url=public_url)


def _parse_port(value: str | None) -> int:
    if not value:
        return DEFAULT_PORT
    if not value.isdigit() or not 0 < int(value) < 65536:
        raise ConfigError("WEB_PORT must be a port number from 1 to 65535.")
    return int(value)


def _parse_public_url(value: str | None) -> str:
    if not value:
        return DEFAULT_PUBLIC_URL
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        url, port = None, None
    if (
        url is None
        or url.scheme not in ("http", "https")
        or not url.hostname
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.username is not None
    ):
        raise ConfigError(
            "PUBLIC_URL must be the server's public URL with scheme, host and "
            "optional port only, like https://mcp.example.com."
        )
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    # Without the scheme's default port, as clients send it in the Host header.
    if port is not None and port != _DEFAULT_PORTS[url.scheme]:
        host = f"{host}:{port}"
    return f"{url.scheme}://{host}"


class NoCredentialVault:
    """The hosted credential source until the NT-hash vault (T054, T056).

    It holds no credentials. No caller can reach it yet: tokens are issued only
    after the login page (T053) has signed a student in.
    """

    async def credentials(self, user_id: str) -> CmsCredentials:
        raise LookupError("Hosted mode has no credential vault yet.")

    async def mark_invalid(self, user_id: str) -> None:
        return None


def token_user_id(_: Context[Any, Any]) -> str:
    """The caller's user ID: the subject of the bearer token of this request."""
    token = get_access_token()
    if token is None or not token.subject:
        # The bearer gate on /mcp lets no request through without a token, so
        # this means a token verifier returned a token without a subject.
        logger.error("token_without_subject")
        raise RuntimeError("The request has no authenticated user.")
    return token.subject


def auth_settings(settings: WebSettings) -> AuthSettings:
    """The server is an OAuth protected resource at `PUBLIC_URL/mcp`.

    The authorization server is at `PUBLIC_URL` itself (T052), with dynamic client
    registration and revocation. Tokens must be issued for this resource (RFC
    8707), so a token for another server is refused, and must carry `SCOPE`.
    """
    return AuthSettings(
        issuer_url=AnyHttpUrl(settings.public_url),
        resource_server_url=AnyHttpUrl(settings.resource_url),
        validate_token_resource=True,
        required_scopes=[SCOPE],
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
        ),
        revocation_options=RevocationOptions(enabled=True),
    )


def transport_security(settings: WebSettings) -> TransportSecuritySettings:
    """Accept requests only for the public host, and browser requests from its origin.

    This is the MCP transport's Host and Origin check (DNS rebinding). With a
    loopback `PUBLIC_URL`, as in local development, any loopback host and port
    is accepted too.
    """
    url = urlsplit(settings.public_url)
    hosts = [url.netloc]
    origins = [settings.public_url]
    if url.hostname in _LOOPBACK_NAMES:
        hosts += _LOOPBACK_HOSTS
        origins += _LOOPBACK_ORIGINS
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def create_hosted_server(
    settings: WebSettings,
    *,
    source: CredentialSource,
    auth_server_provider: OAuthAuthorizationServerProvider[Any, Any, Any] | None = None,
    token_verifier: TokenVerifier | None = None,
    pool_factory: Callable[[CredentialSource], SessionPool] = SessionPool,
) -> GiuServer:
    """The MCP server for hosted mode: bearer tokens required, one user per token.

    Pass exactly one of `auth_server_provider` (production: this server issues
    the tokens and serves the OAuth endpoints) or `token_verifier` (tests).
    """
    if (auth_server_provider is None) == (token_verifier is None):
        raise ValueError("Pass exactly one of auth_server_provider and token_verifier.")
    return create_server(
        source,
        token_user_id,
        pool_factory=pool_factory,
        auth=auth_settings(settings),
        token_verifier=token_verifier,
        auth_server_provider=auth_server_provider,
    )


def add_login_placeholder(server: GiuServer) -> None:
    """Serve `LOGIN_PATH` with HTTP 503 until the login page (T053) replaces it.

    `/authorize` redirects the browser there, so no sign-in completes and no
    token is issued yet.
    """

    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        LOGIN_PATH, methods=["GET", "POST"], include_in_schema=False
    )
    async def login(_: Request) -> Response:
        return PlainTextResponse(
            "Signing in is not available yet.",
            status_code=503,
            headers={"cache-control": "no-store"},
        )


def create_web_app(settings: WebSettings, server: GiuServer) -> Starlette:
    """The ASGI app: the MCP endpoint at `/mcp`, behind the bearer gate.

    Routes added with `server.custom_route` before this call are served too,
    without authentication.
    """
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        transport_security=transport_security(settings),
        host=settings.host,
    )


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu web`: serves MCP over Streamable HTTP until stopped."""
    try:
        config = load_settings(environ)
        settings = load_web_settings(environ)
    except ConfigError as exc:
        print(f"mcp-giu web: {exc}", file=sys.stderr)
        return 1
    # The engine connects on first use: the first OAuth request or token check.
    provider = GiuOAuthProvider(
        create_engine(config),
        public_url=settings.public_url,
        resource_url=settings.resource_url,
    )
    server = create_hosted_server(
        settings, auth_server_provider=provider, source=NoCredentialVault()
    )
    add_login_placeholder(server)
    app = create_web_app(settings, server)
    print(
        f"mcp-giu web: hosted mode, MCP over Streamable HTTP at "
        f"{settings.resource_url}, listening on {settings.host}:{settings.port}. "
        f"Every request needs a bearer token from the OAuth server at "
        f"{settings.public_url}; none is issued until the login page (T053).",
        file=sys.stderr,
    )
    logger.info(
        "web_started",
        extra={
            "resource_url": settings.resource_url,
            "host": settings.host,
            "port": settings.port,
        },
    )
    # No access log: it would hold client IPs (docs/engineering/security.md#logging-rules).
    uvicorn.run(app, host=settings.host, port=settings.port, access_log=False)
    return 0
