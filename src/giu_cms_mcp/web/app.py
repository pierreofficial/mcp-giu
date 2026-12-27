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
`/revoke`. Clients' secrets are stored as hashes only, so `/token` and `/revoke`
authenticate clients with `giu_cms_mcp.auth.client_auth` instead of the SDK's
authenticator. `/authorize` hands the browser to the login page at `/login`
(`giu_cms_mcp.web.login`, T053), which checks the student's username and password
with one CMS login, stores the username and NT hash in the vault
(`giu_cms_mcp.auth.vault`, T054), encrypted with a per-connection key that goes into
the tokens, and then completes the authorization.

A tool call runs as the token's subject, with the CMS credentials of the token's
connection: the session pool opens that connection's vault entry with the key in
the token (`giu_cms_mcp.auth.vault_source`, T056). The pool keeps one CMS session
per student, shared by all their connections. The first CMS 401 ends every
connection of the student, and a successful sign-in on the login page resets the
student's session, so the next tool call logs in with the new credentials.

A connection ends when the AI app revokes its token at `/revoke`: its row, vault
entry and tokens are deleted, and the student's other connections keep working.
The page at `/disconnect` (`giu_cms_mcp.web.disconnect`, T057) checks the
student's username and password, then ends every connection and deletes all their
personal data. Both reset the student's CMS session
(`giu_cms_mcp.auth.disconnect`).

Login attempts are limited per username and per client IP in Postgres
(`giu_cms_mcp.auth.login_limiter`, T055), on the login and the disconnect page, and
`/register` per client IP
(`giu_cms_mcp.web.rate_limit`). The client IP is the TCP peer, or, from a proxy in
`GIU_TRUSTED_PROXIES`, the address it forwarded (`giu_cms_mcp.web.client_ip`).

`GET /healthz` (`giu_cms_mcp.web.health`, T063) needs no token: it answers 200 when
Postgres answers `SELECT 1` in time and 503 otherwise, without any CMS request.

With `SITE_URL` set, the pages link to the public website (its privacy and home
pages), and `GET /privacy` and `GET /` redirect there (`giu_cms_mcp.web.website`,
T107).

The `initialize` answer names the server "GIU MCP" with its version, website and
icons, and the brand icons are served at the root, such as `/favicon.ico` and
`/icon-512.png` (`giu_cms_mcp.web.icons`, T131), so AI apps show the logo.

The server's settings come from `WEB_HOST`, `WEB_PORT`, `PUBLIC_URL`, `SITE_URL`,
`GIU_TRUSTED_PROXIES`, `TELEGRAM_BOT_USERNAME` and `GIU_HMAC_KEY`
(docs/engineering/dev-setup.md#environment-variables).
"""

import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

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
from sqlalchemy import Engine
from starlette.applications import Starlette
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from giu_cms_mcp.auth.client_auth import replace_client_authenticator
from giu_cms_mcp.auth.disconnect import Disconnector
from giu_cms_mcp.auth.login_guard import LoginGuard
from giu_cms_mcp.auth.login_limiter import PostgresLoginLimiter
from giu_cms_mcp.auth.notifier_vault import NotifierPublicKey, load_web_notifier_key
from giu_cms_mcp.auth.oauth import SCOPE, GiuOAuthProvider
from giu_cms_mcp.auth.password_expiry import PasswordNotes
from giu_cms_mcp.auth.telegram_link import TelegramNotifications
from giu_cms_mcp.auth.vault import KeyedHasher, NtHashVault
from giu_cms_mcp.auth.vault_source import VaultCredentialSource
from giu_cms_mcp.cms.kill_switch import KillSwitch, configure_kill_switch
from giu_cms_mcp.cms.rate_budget import (
    CMS_GLOBAL_RPS_VARIABLE,
    PORTAL_GLOBAL_RPS_VARIABLE,
    SharedRateBudget,
    create_budget_engine,
    parse_rps,
)
from giu_cms_mcp.cms.rate_limiter import GLOBAL_REQUESTS_PER_SECOND, GlobalRateLimiter
from giu_cms_mcp.cms.session_pool import CredentialSource, SessionPool
from giu_cms_mcp.config import (
    ConfigError,
    load_password_cycle,
    load_settings,
    load_telegram_bot_username,
)
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.portal.kill_switch import (
    PortalKillSwitch,
    configure_portal_kill_switch,
)
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.store.access import FileAccess
from giu_cms_mcp.store.announcements import AnnouncementHistory
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.cache import UserCache
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.grade_access import GradeAccess
from giu_cms_mcp.store.notifications import Upstream
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import SearchIndex
from giu_cms_mcp.store.sync import SyncStateStore, SyncStore
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.user_context import (
    AccessStore,
    AnnouncementHistoryStore,
    ArchiveSearchStore,
    CacheStore,
    GradeAccessStore,
    SearchStore,
)
from giu_cms_mcp.web.client_ip import (
    TRUSTED_PROXIES_VARIABLE,
    ClientIp,
    Network,
    parse_trusted_proxies,
)
from giu_cms_mcp.web.disconnect import DisconnectPage, add_disconnect_page
from giu_cms_mcp.web.health import DatabaseCheck, add_health_check
from giu_cms_mcp.web.icons import add_icons
from giu_cms_mcp.web.login import LoginPage, add_login_page
from giu_cms_mcp.web.rate_limit import RegistrationRateLimit
from giu_cms_mcp.web.refusal_log import McpRefusalLog
from giu_cms_mcp.web.website import add_website_redirects, home_url

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_PUBLIC_URL = "http://localhost:8000"
SITE_URL_VARIABLE = "SITE_URL"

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
    site_url: str | None = None
    """`SITE_URL`: the public website, in the same form as `public_url` (T107). None
    (local development): the pages leave the website links out and nothing redirects
    there."""
    trusted_proxies: tuple[Network, ...] = ()
    """The reverse proxies whose `X-Forwarded-For` gives the client IP (`client_ip`)."""
    cms_global_rps: float = GLOBAL_REQUESTS_PER_SECOND
    """`GIU_CMS_GLOBAL_RPS`: CMS requests per second for the whole server, `web` and
    the notifier together (T059, T116)."""
    portal_global_rps: float = GLOBAL_REQUESTS_PER_SECOND
    """`GIU_PORTAL_GLOBAL_RPS`: student portal requests per second for the whole
    server, `web` and the notifier together (T059, T116)."""
    telegram_bot_username: str | None = None
    """`TELEGRAM_BOT_USERNAME`: the notifications bot students open, without the `@`
    (T112). None: no bot."""
    notifier_key: NotifierPublicKey | None = None
    """The public notifications key copies are wrapped with (T114): set only when
    `NOTIFICATIONS_ENABLED` is on. None: notifications can't be turned on."""

    @property
    def resource_url(self) -> str:
        """The URL of the MCP endpoint: the OAuth protected resource (RFC 9728)."""
        return f"{self.public_url}{MCP_PATH}"


def load_web_settings(environ: Mapping[str, str] | None = None) -> WebSettings:
    """Read `WEB_HOST`, `WEB_PORT`, `PUBLIC_URL`, `SITE_URL`, `GIU_TRUSTED_PROXIES`,
    `GIU_CMS_GLOBAL_RPS`, `GIU_PORTAL_GLOBAL_RPS`, `TELEGRAM_BOT_USERNAME`, and
    `NOTIFICATIONS_ENABLED` with the notifications key it then requires.

    The variables come from `environ`, by default the process environment.

    An empty variable counts as unset. Raises `ConfigError` naming an invalid variable.
    """
    env = os.environ if environ is None else environ
    host = env.get("WEB_HOST") or DEFAULT_HOST
    port = _parse_port(env.get("WEB_PORT"))
    public_url = _parse_public_url(env.get("PUBLIC_URL"))
    site_url = env.get(SITE_URL_VARIABLE)
    trusted_proxies = parse_trusted_proxies(env.get(TRUSTED_PROXIES_VARIABLE))
    return WebSettings(
        host=host,
        port=port,
        public_url=public_url,
        site_url=_parse_site_url(site_url) if site_url else None,
        trusted_proxies=trusted_proxies,
        cms_global_rps=_parse_rps(env, CMS_GLOBAL_RPS_VARIABLE),
        portal_global_rps=_parse_rps(env, PORTAL_GLOBAL_RPS_VARIABLE),
        telegram_bot_username=load_telegram_bot_username(env),
        notifier_key=load_web_notifier_key(env),
    )


def _parse_rps(env: Mapping[str, str], name: str) -> float:
    return parse_rps(env, name, GLOBAL_REQUESTS_PER_SECOND)


def _parse_port(value: str | None) -> int:
    if not value:
        return DEFAULT_PORT
    if not value.isdigit() or not 0 < int(value) < 65536:
        raise ConfigError("WEB_PORT must be a port number from 1 to 65535.")
    return int(value)


def _parse_public_url(value: str | None) -> str:
    if not value:
        return DEFAULT_PUBLIC_URL
    origin = _origin(value)
    if origin is None:
        raise ConfigError(
            "PUBLIC_URL must be the server's public URL with scheme, host and "
            "optional port only, like https://mcp.example.com."
        )
    return origin


def _parse_site_url(value: str) -> str:
    origin = _origin(value)
    if origin is None:
        raise ConfigError(
            f"{SITE_URL_VARIABLE} must be the website's address with scheme, host and "
            "optional port only, like https://example.com."
        )
    return origin


def _origin(value: str) -> str | None:
    """`value` as `scheme://host[:port]`, or None if it is more or less than that."""
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return None
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.username is not None
    ):
        return None
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    # Without the scheme's default port, as clients send it in the Host header.
    if port is not None and port != _DEFAULT_PORTS[url.scheme]:
        host = f"{host}:{port}"
    return f"{url.scheme}://{host}"


def telegram_notifications(
    settings: WebSettings, engine: Engine
) -> TelegramNotifications | None:
    """Telegram notifications (T115), or None while `NOTIFICATIONS_ENABLED` is off
    or there is no bot: linking is then unavailable."""
    if settings.notifier_key is None or settings.telegram_bot_username is None:
        return None
    return TelegramNotifications(
        engine,
        settings.notifier_key,
        settings.telegram_bot_username,
        site_url=settings.site_url,
    )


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
    file_reader: FileReader | None = None,
    cache: CacheStore | None = None,
    file_access: AccessStore | None = None,
    history: AnnouncementHistoryStore | None = None,
    search_index: SearchStore | None = None,
    sync_state: SyncStore | None = None,
    archive_search: ArchiveSearchStore | None = None,
    grade_access: GradeAccessStore | None = None,
    notifications: TelegramNotifications | None = None,
    password_notes: PasswordNotes | None = None,
    load_courses: bool = False,
) -> GiuServer:
    """The MCP server for hosted mode: bearer tokens required, one user per token.

    Pass exactly one of `auth_server_provider` (production: this server issues
    the tokens and serves the OAuth endpoints) or `token_verifier` (tests).
    `file_reader` serves `read_file` (T039); `cache` is the per-user cache (T041),
    `file_access` keeps the file access rule (T042), `history` the announcement
    history (T045), `search_index` is the full-text index (T043) and `sync_state`
    keeps where a sync stopped (T049), all keyed by the token's user;
    `archive_search` searches the shared student archive (T081);
    `grade_access` says which students turned grade access on (T093);
    `notifications` is Telegram notifications (T115), when they are enabled;
    `password_notes` adds the password expiry note to tool replies (T123);
    `load_courses` loads the files of a course after a student opens it (T163).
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
        file_reader=file_reader,
        cache=cache,
        file_access=file_access,
        history=history,
        search_index=search_index,
        sync_state=sync_state,
        archive_search=archive_search,
        grade_access=grade_access,
        notifications=notifications,
        password_notes=password_notes,
        load_courses=load_courses,
        client_name=(
            auth_server_provider.current_client_name
            if isinstance(auth_server_provider, GiuOAuthProvider)
            else None
        ),
        public_url=settings.public_url,
        website_url=home_url(settings.site_url) if settings.site_url else None,
    )


def create_web_app(settings: WebSettings, server: GiuServer) -> Starlette:
    """The ASGI app: the MCP endpoint at `/mcp`, behind the bearer gate.

    Routes added with `server.custom_route` before this call are served too,
    without authentication. `POST /register` is limited per client IP. With a
    `GiuOAuthProvider`, `/token` and `/revoke` check client secrets against their
    stored hashes (`giu_cms_mcp.auth.client_auth`).

    `/mcp` is stateless (T137): each POST stands on its own with its bearer token,
    and a session ID is neither issued nor read, so a chat keeps working after a
    restart. The CMS session pool still lives as long as the app.

    An error response on `/mcp` is logged as `mcp_request_refused` (`McpRefusalLog`,
    T138).
    """
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        transport_security=transport_security(settings),
        host=settings.host,
    )
    # The SDK keeps the provider private and builds its own authenticator from it.
    provider = server._auth_server_provider
    if isinstance(provider, GiuOAuthProvider):
        replace_client_authenticator(app, provider)
    app.add_middleware(
        RegistrationRateLimit, client_ip=ClientIp(settings.trusted_proxies)
    )
    if urlsplit(settings.public_url).scheme == "https":
        app.add_middleware(StrictTransportSecurity)
    app.add_middleware(McpRefusalLog, path=MCP_PATH)
    return app


HSTS_HEADER = b"max-age=31536000"
"""One year, this host only: other apps share `*.azurecontainerapps.io`."""


class StrictTransportSecurity:
    """ASGI middleware: adds `Strict-Transport-Security` to every HTTP response.

    Only added when `PUBLIC_URL` is https, so browsers never send a student's
    password to this host over plain HTTP, even from an `http://` link.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_hsts(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"strict-transport-security"
                ]
                headers.append((b"strict-transport-security", HSTS_HEADER))
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, send_with_hsts)


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu web`: serves MCP over Streamable HTTP until stopped."""
    try:
        config = load_settings(environ)
        settings = load_web_settings(environ)
        hasher = KeyedHasher(config.hmac_key())
        kill_switch = KillSwitch.from_settings(config)
        portal_kill_switch = PortalKillSwitch.from_settings(config)
        password_cycle = load_password_cycle(environ)
    except ConfigError as exc:
        print(f"mcp-giu web: {exc}", file=sys.stderr)
        return 1
    # The engine connects on first use: the first OAuth request or token check.
    engine = create_engine(config)
    vault = NtHashVault(engine, hasher)
    # One pool for the process, so the login page and every disconnect can reset a
    # student's session.
    source = VaultCredentialSource(vault)
    # The global caps are shared with the notifier through Postgres (T116); the
    # in-process caps take over while the database can't be reached.
    budget_engine = create_budget_engine(config)
    pool = SessionPool(
        source,
        global_limiter=SharedRateBudget(
            budget_engine,
            upstream=Upstream.CMS,
            per_second=settings.cms_global_rps,
            fallback=GlobalRateLimiter(
                per_second=settings.cms_global_rps, upstream="cms"
            ),
        ),
        portal_global_limiter=SharedRateBudget(
            budget_engine,
            upstream=Upstream.PORTAL,
            per_second=settings.portal_global_rps,
            fallback=GlobalRateLimiter(
                per_second=settings.portal_global_rps, upstream="portal"
            ),
        ),
        on_portal_refused=lambda user_id: vault.portal_refused(UUID(user_id)),
        # One login at a time per student, never after a 401, shared with the
        # notifier through Postgres (T122).
        login_guard=lambda user_id, upstream: LoginGuard(
            engine, UUID(user_id), Upstream(upstream)
        ),
    )
    disconnector = Disconnector(
        vault, on_disconnected=lambda user_id: pool.reset(str(user_id))
    )
    provider = GiuOAuthProvider(
        engine,
        public_url=settings.public_url,
        resource_url=settings.resource_url,
        on_connection_revoked=disconnector.connection_revoked,
    )
    notifications = telegram_notifications(settings, engine)
    server = create_hosted_server(
        settings,
        auth_server_provider=provider,
        source=source,
        pool_factory=lambda _: pool,
        file_reader=FileReader.create(
            engine, FileStore.from_environ(environ), config.download_limits
        ),
        cache=UserCache(engine),
        file_access=FileAccess(engine),
        history=AnnouncementHistory(engine),
        search_index=SearchIndex(engine),
        sync_state=SyncStateStore(engine),
        archive_search=ArchiveSearch(engine),
        grade_access=GradeAccess(engine),
        notifications=notifications,
        password_notes=PasswordNotes.from_engine(engine, password_cycle),
        load_courses=True,
    )
    limiter = PostgresLoginLimiter(engine, hasher)
    client_ip = ClientIp(settings.trusted_proxies)
    page = LoginPage(
        provider,
        public_url=settings.public_url,
        vault=vault,
        limiter=limiter,
        client_ip=client_ip,
        on_signed_in=lambda user_id: pool.reset(str(user_id)),
        site_url=settings.site_url,
        notifications=notifications,
    )
    add_login_page(server, page)
    add_disconnect_page(
        server,
        DisconnectPage(
            public_url=settings.public_url,
            users=vault,
            disconnector=disconnector,
            limiter=limiter,
            client_ip=client_ip,
            site_url=settings.site_url,
        ),
    )
    if settings.site_url is not None:
        add_website_redirects(server, settings.site_url)
    add_health_check(server, DatabaseCheck(engine))
    add_icons(server)
    app = create_web_app(settings, server)
    # Replaces the handler the SDK installs when the server is created.
    configure_logging("web")
    configure_kill_switch(kill_switch)
    configure_portal_kill_switch(portal_kill_switch)
    print(
        f"mcp-giu web: hosted mode, MCP over Streamable HTTP at "
        f"{settings.resource_url}, listening on {settings.host}:{settings.port}. "
        f"Every request needs a bearer token from the OAuth server at "
        f"{settings.public_url}; students sign in at {settings.public_url}/login.",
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
    # Only refused `/mcp` requests are logged, without the caller (`McpRefusalLog`).
    # No uvicorn proxy headers: only `ClientIp` reads X-Forwarded-For, and only from
    # GIU_TRUSTED_PROXIES. No uvicorn log config: its lines go through the JSON
    # handler above like every other library's. No `server: uvicorn` header (T066).
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_config=None,
    )
    return 0
