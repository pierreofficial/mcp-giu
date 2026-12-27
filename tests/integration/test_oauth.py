"""The OAuth authorization server (T052) against the Postgres named by DATABASE_URL.

The provider tests drive `GiuOAuthProvider` directly with a fake clock; the flow test
goes through the SDK's endpoints over HTTP, as an MCP client would.
"""

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx2
import pytest
from alembic import command
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from hosted_app import NoCredentials, serve
from mcp.client import Client
from mcp.client.oauth import BearerAuth
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AuthorizationParams, AuthorizeError, TokenError
from mcp.server.mcpserver import Context
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.auth.oauth import (
    ACCESS_TOKEN_LIFETIME,
    AUTHORIZATION_CODE_LIFETIME,
    MAX_PENDING_AUTHORIZATIONS,
    PENDING_AUTHORIZATION_LIFETIME,
    REFRESH_TOKEN_LIFETIME,
    SCOPE,
    ConnectionGrant,
    GiuOAuthProvider,
    new_connection_key,
)
from giu_cms_mcp.auth.vault import KeyedHasher, NtHashVault
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.config import Secret
from giu_cms_mcp.server import ServerState
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head
from giu_cms_mcp.store.oauth import oauth_clients, oauth_tokens
from giu_cms_mcp.web.app import (
    WebSettings,
    create_hosted_server,
    create_web_app,
    token_user_id,
)
from giu_cms_mcp.web.login import (
    CmsCredentialCheck,
    LoginPage,
    SignedInStudent,
    add_login_page,
)

SETTINGS = WebSettings()
REDIRECT_URI = "http://127.0.0.1:33418/callback"
DAY = 24 * 60 * 60


class FakeClock:
    def __init__(self) -> None:
        # The SDK checks code and refresh token expiry against the real time, so the
        # fake clock never runs behind it.
        self.now = time.time()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RevokedConnections:
    def __init__(self) -> None:
        self.ids: list[UUID] = []

    async def __call__(self, connection_id: UUID) -> None:
        self.ids.append(connection_id)


TEST_HMAC_KEY = Secret(b"test-hmac-key-" * 3)


class Grants:
    """Creates connections in the vault, as the login page does after a sign-in."""

    def __init__(self, engine: Engine) -> None:
        self.vault = NtHashVault(engine, KeyedHasher(TEST_HMAC_KEY))

    def __call__(self, client: OAuthClientInformationFull) -> ConnectionGrant:
        student = SignedInStudent(
            username=Secret(f"student.{secrets.token_hex(4)}"),
            nt_hash=Secret(secrets.token_hex(16)),
            client_id=client.client_id or "",
        )
        return asyncio.run(self.vault.create_connection(student, new_connection_key()))


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        # Connections, vault entries and tokens go with their users and clients.
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
    yield migrated_engine


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def revoked() -> RevokedConnections:
    return RevokedConnections()


@pytest.fixture
def grants(engine: Engine) -> Grants:
    return Grants(engine)


@pytest.fixture
def provider(
    engine: Engine, clock: FakeClock, revoked: RevokedConnections
) -> GiuOAuthProvider:
    return GiuOAuthProvider(
        engine,
        public_url=SETTINGS.public_url,
        resource_url=SETTINGS.resource_url,
        clock=clock,
        on_connection_revoked=revoked,
    )


def register(
    provider: GiuOAuthProvider, name: str | None = None
) -> OAuthClientInformationFull:
    client = OAuthClientInformationFull(
        client_id=secrets.token_hex(8),
        client_name=name,
        client_secret=secrets.token_hex(32),
        redirect_uris=[AnyUrl(REDIRECT_URI)],
        token_endpoint_auth_method="client_secret_post",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        scope=SCOPE,
    )
    asyncio.run(provider.register_client(client))
    return client


def authorization_params(**overrides: Any) -> AuthorizationParams:
    values: dict[str, Any] = {
        "state": "state-1",
        "scopes": [SCOPE],
        "code_challenge": "c" * 43,
        "redirect_uri": AnyUrl(REDIRECT_URI),
        "redirect_uri_provided_explicitly": True,
        "resource": SETTINGS.resource_url,
    }
    return AuthorizationParams(**(values | overrides))


def start(
    provider: GiuOAuthProvider, client: OAuthClientInformationFull, **overrides: Any
) -> str:
    """Run `/authorize`; returns the ID of the request the login page receives."""
    url = asyncio.run(provider.authorize(client, authorization_params(**overrides)))
    assert url.startswith(f"{SETTINGS.public_url}/login?")
    return parse_qs(urlsplit(url).query)["request"][0]


def redirect_query(url: str) -> dict[str, str]:
    assert url.startswith(f"{REDIRECT_URI}?")
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def sign_in(
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    grant: ConnectionGrant,
) -> str:
    """The student signs in on the login page; returns the authorization code."""
    request_id = start(provider, client)
    url = asyncio.run(provider.complete_authorization(request_id, grant))
    query = redirect_query(url)
    assert query["state"] == "state-1"
    return query["code"]


def exchange_code(
    provider: GiuOAuthProvider, client: OAuthClientInformationFull, code: str
) -> OAuthToken:
    loaded = asyncio.run(provider.load_authorization_code(client, code))
    assert loaded is not None
    return asyncio.run(provider.exchange_authorization_code(client, loaded))


def connect(
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    grant: ConnectionGrant,
) -> OAuthToken:
    return exchange_code(provider, client, sign_in(provider, client, grant))


def refresh(
    provider: GiuOAuthProvider, client: OAuthClientInformationFull, token: str
) -> OAuthToken:
    loaded = asyncio.run(provider.load_refresh_token(client, token))
    if loaded is None:
        raise TokenError("invalid_grant", "unknown refresh token")
    return asyncio.run(provider.exchange_refresh_token(client, loaded, loaded.scopes))


def can_use(provider: GiuOAuthProvider, tokens: OAuthToken) -> bool:
    return asyncio.run(provider.load_access_token(tokens.access_token)) is not None


def test_migration_creates_the_tables(engine: Engine) -> None:
    schema = inspect(engine)
    assert {c["name"] for c in schema.get_columns("oauth_clients")} == {
        "client_id",
        "metadata",
        "client_secret_hash",
        "created_at",
    }
    assert {c["name"] for c in schema.get_columns("oauth_tokens")} == {
        "token_hash",
        "kind",
        "client_id",
        "connection_id",
        "user_id",
        "scopes",
        "resource",
        "code_challenge",
        "redirect_uri",
        "redirect_uri_provided_explicitly",
        "created_at",
        "expires_at",
        "revoked_at",
    }
    foreign_keys = {
        fk["referred_table"]: fk for fk in schema.get_foreign_keys("oauth_tokens")
    }
    assert foreign_keys["oauth_clients"]["options"].get("ondelete") == "CASCADE"
    # A token belongs to a connection of its user (T054).
    connection_fk = foreign_keys["connections"]
    assert connection_fk["constrained_columns"] == ["connection_id", "user_id"]
    assert connection_fk["referred_columns"] == ["id", "user_id"]
    assert connection_fk["options"].get("ondelete") == "CASCADE"


def test_downgrade_removes_the_tables_and_upgrade_restores_them(
    engine: Engine,
) -> None:
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0003")
        schema = inspect(engine)
        assert not schema.has_table("oauth_tokens")
        assert not schema.has_table("oauth_clients")
    finally:
        upgrade_to_head(engine)
    assert inspect(engine).has_table("oauth_tokens")


def test_a_registered_client_is_found_again_without_its_secret(
    engine: Engine, provider: GiuOAuthProvider
) -> None:
    client = register(provider)
    assert client.client_secret is not None

    found = asyncio.run(provider.get_client(client.client_id or ""))
    stored = asyncio.run(provider.load_client(client.client_id or ""))

    assert found == client.model_copy(update={"client_secret": None})
    assert stored is not None and stored.info == found
    assert stored.secret_hash == hashlib.sha256(client.client_secret.encode()).digest()
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT row_to_json(c)::text FROM oauth_clients c")
        )
        assert client.client_secret not in row.scalar_one()
    assert asyncio.run(provider.get_client("unknown")) is None
    assert asyncio.run(provider.load_client("unknown")) is None


def test_the_calling_app_is_known_by_the_name_it_registered_with(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    async def name_for(tokens: OAuthToken | None) -> str | None:
        user = None
        if tokens is not None:
            access = await provider.load_access_token(tokens.access_token)
            assert access is not None
            user = AuthenticatedUser(access)
        reset = auth_context_var.set(user)
        try:
            return await provider.current_client_name()
        finally:
            auth_context_var.reset(reset)

    named, unnamed = (
        connect(provider, client, grants(client))
        for client in (register(provider, "ChatGPT"), register(provider))
    )

    assert asyncio.run(name_for(named)) == "ChatGPT"
    assert asyncio.run(name_for(unnamed)) is None
    assert asyncio.run(name_for(None)) is None


def test_a_public_client_has_no_secret_hash(provider: GiuOAuthProvider) -> None:
    client = OAuthClientInformationFull(
        client_id=secrets.token_hex(8),
        redirect_uris=[AnyUrl(REDIRECT_URI)],
        token_endpoint_auth_method="none",
    )
    asyncio.run(provider.register_client(client))

    stored = asyncio.run(provider.load_client(client.client_id or ""))

    assert stored is not None and stored.secret_hash is None
    assert stored.info == client


def test_a_plain_secret_cannot_be_stored(engine: Engine) -> None:
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            insert(oauth_clients).values(
                client_id="plain",
                metadata={"client_secret": "s"},
                created_at=datetime.now(UTC),
            )
        )


def test_migration_0009_hashes_the_existing_secrets(engine: Engine) -> None:
    secret = secrets.token_hex(32)
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0008")
            connection.execute(
                text(
                    "INSERT INTO oauth_clients (client_id, metadata) VALUES"
                    " ('confidential', CAST(:secret_metadata AS jsonb)),"
                    " ('public', CAST(:public_metadata AS jsonb))"
                ),
                {
                    "secret_metadata": json.dumps(
                        {"client_id": "confidential", "client_secret": secret}
                    ),
                    "public_metadata": json.dumps({"client_id": "public"}),
                },
            )
            command.upgrade(config, "0009")
            upgraded: dict[str, str] = dict(
                connection.execute(
                    text("SELECT client_id, row_to_json(c)::text FROM oauth_clients c")
                ).all()
            )
            hashes: dict[str, bytes | None] = dict(
                connection.execute(
                    text("SELECT client_id, client_secret_hash FROM oauth_clients")
                ).all()
            )
            command.downgrade(config, "0008")
            downgraded = connection.execute(
                text(
                    "SELECT metadata FROM oauth_clients WHERE client_id = 'confidential'"
                )
            ).scalar_one()
        assert "client_secret_hash" not in {
            c["name"] for c in inspect(engine).get_columns("oauth_clients")
        }
    finally:
        upgrade_to_head(engine)

    assert hashes == {
        "confidential": hashlib.sha256(secret.encode()).digest(),
        "public": None,
    }
    assert secret not in upgraded["confidential"]
    # The plain secret can't come back: the client must register again.
    assert downgraded == {"client_id": "confidential"}


def test_access_token_lasts_an_hour_and_carries_the_connection(
    provider: GiuOAuthProvider, clock: FakeClock, grants: Grants
) -> None:
    client = register(provider)
    grant = grants(client)
    tokens = connect(provider, client, grant)

    assert tokens.expires_in == ACCESS_TOKEN_LIFETIME == 3600
    assert tokens.scope == SCOPE
    loaded = asyncio.run(provider.load_access_token(tokens.access_token))
    assert loaded is not None
    assert loaded.subject == str(grant.user_id)
    assert loaded.client_id == client.client_id
    assert loaded.resource == SETTINGS.resource_url
    assert loaded.connection_id == grant.connection_id
    assert (
        loaded.connection_key.get_secret_value()
        == grant.connection_key.get_secret_value()
    )

    clock.advance(ACCESS_TOKEN_LIFETIME - 1)
    assert can_use(provider, tokens)
    clock.advance(1)
    assert not can_use(provider, tokens)


def test_refresh_issues_a_new_hour_and_another_90_days(
    provider: GiuOAuthProvider, clock: FakeClock, grants: Grants
) -> None:
    client = register(provider)
    tokens = connect(provider, client, grants(client))

    clock.advance(ACCESS_TOKEN_LIFETIME)
    renewed = refresh(provider, client, tokens.refresh_token or "")
    assert can_use(provider, renewed)
    assert renewed.refresh_token != tokens.refresh_token

    # Each refresh token lasts 90 days from when it was issued.
    clock.advance(REFRESH_TOKEN_LIFETIME - 1)
    renewed = refresh(provider, client, renewed.refresh_token or "")
    assert can_use(provider, renewed)

    clock.advance(REFRESH_TOKEN_LIFETIME)
    assert (
        asyncio.run(provider.load_refresh_token(client, renewed.refresh_token or ""))
        is None
    )


def test_refresh_revokes_the_previous_access_token(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client = register(provider)
    tokens = connect(provider, client, grants(client))

    renewed = refresh(provider, client, tokens.refresh_token or "")

    assert not can_use(provider, tokens)
    assert can_use(provider, renewed)


def test_a_code_works_once_and_reusing_it_revokes_the_connection(
    provider: GiuOAuthProvider, revoked: RevokedConnections, grants: Grants
) -> None:
    client = register(provider)
    grant = grants(client)
    code = sign_in(provider, client, grant)
    tokens = exchange_code(provider, client, code)

    assert asyncio.run(provider.load_authorization_code(client, code)) is None
    assert not can_use(provider, tokens)
    assert (
        asyncio.run(provider.load_refresh_token(client, tokens.refresh_token or ""))
        is None
    )
    assert revoked.ids == [grant.connection_id]


def test_only_one_of_two_concurrent_exchanges_gets_tokens(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client = register(provider)
    code = sign_in(provider, client, grants(client))
    loaded = asyncio.run(provider.load_authorization_code(client, code))
    assert loaded is not None

    asyncio.run(provider.exchange_authorization_code(client, loaded))
    with pytest.raises(TokenError) as excinfo:
        asyncio.run(provider.exchange_authorization_code(client, loaded))
    assert excinfo.value.error == "invalid_grant"


def test_a_code_expires_after_5_minutes(
    provider: GiuOAuthProvider, clock: FakeClock, grants: Grants
) -> None:
    client = register(provider)
    code = sign_in(provider, client, grants(client))

    clock.advance(AUTHORIZATION_CODE_LIFETIME)

    assert asyncio.run(provider.load_authorization_code(client, code)) is None


def test_a_code_or_refresh_token_of_another_client_is_unknown(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client, other = register(provider), register(provider)
    code = sign_in(provider, client, grants(client))
    assert asyncio.run(provider.load_authorization_code(other, code)) is None

    tokens = exchange_code(provider, client, code)
    assert (
        asyncio.run(provider.load_refresh_token(other, tokens.refresh_token or ""))
        is None
    )
    assert can_use(provider, tokens)


def test_reusing_a_rotated_refresh_token_revokes_the_connection(
    provider: GiuOAuthProvider, revoked: RevokedConnections, grants: Grants
) -> None:
    client = register(provider)
    grant = grants(client)
    tokens = connect(provider, client, grant)
    renewed = refresh(provider, client, tokens.refresh_token or "")

    assert (
        asyncio.run(provider.load_refresh_token(client, tokens.refresh_token or ""))
        is None
    )
    assert not can_use(provider, renewed)
    assert (
        asyncio.run(provider.load_refresh_token(client, renewed.refresh_token or ""))
        is None
    )
    assert revoked.ids == [grant.connection_id]


def test_revoking_a_token_revokes_the_connection_only(
    provider: GiuOAuthProvider, revoked: RevokedConnections, grants: Grants
) -> None:
    client = register(provider)
    grant = grants(client)
    tokens = connect(provider, client, grant)
    other = connect(provider, client, grants(client))
    loaded = asyncio.run(provider.load_access_token(tokens.access_token))
    assert loaded is not None

    asyncio.run(provider.revoke_token(loaded))

    assert not can_use(provider, tokens)
    assert (
        asyncio.run(provider.load_refresh_token(client, tokens.refresh_token or ""))
        is None
    )
    assert can_use(provider, other)
    assert revoked.ids == [grant.connection_id]


@pytest.mark.parametrize(
    "token",
    [
        "",
        "giu_at_",
        "giu_at_" + "A" * 86,
        "giu_at_" + "A" * 85 + "!",
        "giu_rt_" + "A" * 86,
        "Bearer giu_at_" + "A" * 86,
    ],
)
def test_malformed_or_unknown_tokens_are_rejected(
    provider: GiuOAuthProvider, token: str
) -> None:
    assert asyncio.run(provider.load_access_token(token)) is None


def test_a_token_with_another_key_is_rejected(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client = register(provider)
    tokens = connect(provider, client, grants(client))
    raw = base64.urlsafe_b64decode(tokens.access_token[len("giu_at_") :] + "==")
    forged = raw[:32] + secrets.token_bytes(32)
    token = "giu_at_" + base64.urlsafe_b64encode(forged).rstrip(b"=").decode()

    assert asyncio.run(provider.load_access_token(token)) is None


def test_authorize_rejects_another_resource(provider: GiuOAuthProvider) -> None:
    client = register(provider)

    with pytest.raises(AuthorizeError) as excinfo:
        start(provider, client, resource="https://other.example.com/mcp")
    assert excinfo.value.error == "invalid_target"


def test_authorize_defaults_the_resource_and_scope(provider: GiuOAuthProvider) -> None:
    client = register(provider)
    request_id = start(provider, client, resource=None, scopes=None)

    pending = provider.pending_authorization(request_id)
    assert pending is not None
    assert pending.resource == SETTINGS.resource_url
    assert pending.scopes == [SCOPE]
    assert pending.client_id == client.client_id


def test_denying_redirects_back_with_access_denied(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client = register(provider)
    request_id = start(provider, client)

    query = redirect_query(provider.deny_authorization(request_id))

    assert query == {"error": "access_denied", "state": "state-1"}
    assert provider.pending_authorization(request_id) is None
    with pytest.raises(LookupError):
        asyncio.run(provider.complete_authorization(request_id, grants(client)))


def test_a_sign_in_request_expires_after_10_minutes(
    provider: GiuOAuthProvider, clock: FakeClock, grants: Grants
) -> None:
    client = register(provider)
    request_id = start(provider, client)

    clock.advance(PENDING_AUTHORIZATION_LIFETIME)

    assert provider.pending_authorization(request_id) is None
    with pytest.raises(LookupError):
        asyncio.run(provider.complete_authorization(request_id, grants(client)))
    with pytest.raises(LookupError):
        provider.deny_authorization("unknown")


def test_too_many_sign_ins_in_progress_are_refused(
    provider: GiuOAuthProvider, clock: FakeClock
) -> None:
    client = register(provider)

    async def fill() -> None:
        for _ in range(MAX_PENDING_AUTHORIZATIONS):
            await provider.authorize(client, authorization_params())

    asyncio.run(fill())

    with pytest.raises(AuthorizeError) as excinfo:
        start(provider, client)
    assert excinfo.value.error == "temporarily_unavailable"

    # Expired requests make room again.
    clock.advance(PENDING_AUTHORIZATION_LIFETIME)
    start(provider, client)


def test_the_connection_key_must_be_32_bytes(provider: GiuOAuthProvider) -> None:
    client = register(provider)
    request_id = start(provider, client)
    grant = ConnectionGrant(uuid4(), uuid4(), Secret(b"short"))

    with pytest.raises(ValueError, match="32 bytes"):
        asyncio.run(provider.complete_authorization(request_id, grant))


def test_the_connection_key_is_kept_out_of_reprs_and_dumps(
    provider: GiuOAuthProvider, grants: Grants
) -> None:
    client = register(provider)
    grant = grants(client)
    tokens = connect(provider, client, grant)
    loaded = asyncio.run(provider.load_access_token(tokens.access_token))
    assert loaded is not None
    key = grant.connection_key.get_secret_value()

    for text_form in (repr(loaded), str(loaded.model_dump()), repr(grant)):
        assert key.hex() not in text_form
        assert repr(key) not in text_form
    assert "connection_key" not in loaded.model_dump()


def test_expired_codes_and_tokens_are_deleted(
    engine: Engine, provider: GiuOAuthProvider, clock: FakeClock, grants: Grants
) -> None:
    client = register(provider)
    connect(provider, client, grants(client))
    clock.advance(REFRESH_TOKEN_LIFETIME)

    connect(provider, client, grants(client))

    with engine.connect() as connection:
        kinds = connection.execute(select(oauth_tokens.c.kind)).scalars().all()
    # Only the new connection's spent code and its access and refresh tokens remain.
    assert sorted(kinds) == ["access", "auth_code", "refresh"]


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class KnownConnections:
    """The vault, recording the connections the login page creates."""

    def __init__(self, engine: Engine) -> None:
        self.vault = NtHashVault(engine, KeyedHasher(TEST_HMAC_KEY))
        self.students: list[SignedInStudent] = []
        self.grants: list[ConnectionGrant] = []

    async def create_connection(
        self, student: SignedInStudent, connection_key: Secret[bytes]
    ) -> ConnectionGrant:
        self.students.append(student)
        self.grants.append(await self.vault.create_connection(student, connection_key))
        return self.grants[-1]

    async def discard_connection(self, grant: ConnectionGrant) -> None:
        raise AssertionError("nothing to discard")


# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
@pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)
def test_an_mcp_client_connects_refreshes_and_disconnects_over_http(
    engine: Engine,
    revoked: RevokedConnections,
    fake_cms: FakeCms,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    provider = GiuOAuthProvider(
        engine,
        public_url=SETTINGS.public_url,
        resource_url=SETTINGS.resource_url,
        on_connection_revoked=revoked,
    )
    server = create_hosted_server(
        SETTINGS, auth_server_provider=provider, source=NoCredentials()
    )

    @server.tool()
    async def whoami(ctx: Context[ServerState, Any]) -> str:
        return token_user_id(ctx)

    vault = KnownConnections(engine)
    add_login_page(
        server,
        LoginPage(
            provider,
            public_url=SETTINGS.public_url,
            check=CmsCredentialCheck(transport=fake_cms),
            vault=vault,
        ),
    )
    verifier, challenge = pkce()

    async def call_whoami(url: str, token: str) -> str:
        async with Client(f"{url}/mcp", auth=BearerAuth(token)) as mcp_client:
            result = await mcp_client.call_tool("whoami", {})
        assert not result.is_error, result
        return str(result.structured_content)

    def mcp_status(url: str, token: str) -> int:
        return httpx2.post(
            f"{url}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={
                "accept": "application/json, text/event-stream",
                "authorization": f"Bearer {token}",
            },
        ).status_code

    with serve(create_web_app(SETTINGS, server)) as url:
        metadata = httpx2.get(f"{url}/.well-known/oauth-authorization-server").json()
        registered = httpx2.post(
            f"{url}/register",
            json={"redirect_uris": [REDIRECT_URI], "client_name": "Test client"},
        )
        assert registered.status_code == 201, registered.text
        client = registered.json()
        credentials = {
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        }

        authorize = httpx2.get(
            f"{url}/authorize",
            params={
                "response_type": "code",
                "client_id": client["client_id"],
                "redirect_uri": REDIRECT_URI,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "state-1",
                "resource": SETTINGS.resource_url,
            },
            follow_redirects=False,
        )
        assert authorize.status_code == 302, authorize.text
        login = urlsplit(authorize.headers["location"])
        assert f"{login.scheme}://{login.netloc}{login.path}" == (
            f"{SETTINGS.public_url}/login"
        )
        # The student signs in through the login page, in one browser.
        with httpx2.Client(base_url=url, follow_redirects=False) as browser:
            login_page = browser.get(f"/login?{login.query}")
            csrf = re.search(r'name="csrf" value="([^"]+)"', login_page.text)
            assert csrf, login_page.text
            signed_in = browser.post(
                "/login",
                data={
                    "request": parse_qs(login.query)["request"][0],
                    "csrf": csrf.group(1),
                    "username": FAKE_USERNAME,
                    "password": FAKE_PASSWORD,
                    "action": "connect",
                },
            )
        assert signed_in.status_code == 303, signed_in.text
        [grant] = vault.grants
        code = redirect_query(signed_in.headers["location"])["code"]

        token_response = httpx2.post(
            f"{url}/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
                "resource": SETTINGS.resource_url,
                **credentials,
            },
        )
        assert token_response.status_code == 200, token_response.text
        tokens = token_response.json()
        assert token_response.headers["cache-control"] == "no-store"
        assert tokens["token_type"].lower() == "bearer"
        assert tokens["expires_in"] == 3600
        assert tokens["scope"] == SCOPE
        user = asyncio.run(call_whoami(url, tokens["access_token"]))

        refreshed = httpx2.post(
            f"{url}/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                **credentials,
            },
        ).json()
        old_access_status = mcp_status(url, tokens["access_token"])
        refreshed_user = asyncio.run(call_whoami(url, refreshed["access_token"]))

        revocation = httpx2.post(
            f"{url}/revoke",
            data={"token": refreshed["refresh_token"], **credentials},
        )
        revoked_access_status = mcp_status(url, refreshed["access_token"])
        refresh_after_revoke = httpx2.post(
            f"{url}/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refreshed["refresh_token"],
                **credentials,
            },
        )

    assert metadata["issuer"].rstrip("/") == SETTINGS.public_url
    assert metadata["scopes_supported"] == [SCOPE]
    assert metadata["registration_endpoint"] == f"{SETTINGS.public_url}/register"
    assert metadata["revocation_endpoint"] == f"{SETTINGS.public_url}/revoke"
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert login_page.status_code == 200
    assert "Test client" in login_page.text
    assert len(fake_cms.authenticate_messages()) == 1
    [student] = vault.students
    assert student.username.get_secret_value() == FAKE_USERNAME
    assert str(grant.user_id) in user
    assert old_access_status == 401
    assert refreshed_user == user
    assert revocation.status_code == 200
    assert revoked_access_status == 401
    assert refresh_after_revoke.status_code == 400
    assert refresh_after_revoke.json()["error"] == "invalid_grant"
    assert revoked.ids == [grant.connection_id]

    # Neither the database nor the logs hold a code, token, connection key, password
    # or NT hash.
    key = grant.connection_key.get_secret_value()
    nt_hash = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
    secret_values = [
        code,
        tokens["access_token"],
        tokens["refresh_token"],
        refreshed["access_token"],
        refreshed["refresh_token"],
        key.hex(),
        base64.urlsafe_b64encode(key).rstrip(b"=").decode(),
        FAKE_PASSWORD,
        nt_hash.upper(),
        nt_hash.lower(),
    ]
    with engine.connect() as connection:
        stored = "".join(
            connection.execute(
                text(
                    f"SELECT coalesce(string_agg(row_to_json(t)::text, ''), '') FROM {table} t"
                )
            ).scalar_one()
            for table in (
                "oauth_clients",
                "oauth_tokens",
                "users",
                "connections",
                "vault_entries",
            )
        )
    # The vault entry holds the student's username and NT hash for this token only.
    opened = asyncio.run(vault.vault.open(grant.connection_id, grant.connection_key))
    assert opened.username.get_secret_value() == FAKE_USERNAME
    assert opened.nt_hash.get_secret_value() == nt_hash
    # The test's own HTTP client logs the redirect to the AI app, with its code.
    logged = "\n".join(
        f"{record.getMessage()} {record.__dict__}"
        for record in caplog.records
        if not record.name.startswith(("httpx2", "httpcore2"))
    )
    assert {
        "oauth_client_registered",
        "oauth_authorization_started",
        "oauth_code_issued",
        "oauth_tokens_issued",
        "oauth_tokens_refreshed",
        "oauth_connection_revoked",
        "login_page_shown",
        "login_succeeded",
    } <= {record.getMessage() for record in caplog.records}
    for value in [*secret_values, credentials["client_secret"]]:
        assert value not in logged
        assert value not in stored
    assert FAKE_USERNAME not in logged and FAKE_USERNAME not in stored
    assert key.hex() not in stored.replace("\\x", "")


def test_token_and_revoke_check_the_client_secret_against_its_hash(
    provider: GiuOAuthProvider,
) -> None:
    server = create_hosted_server(
        SETTINGS, auth_server_provider=provider, source=NoCredentials()
    )

    def basic(client_id: str, secret: str) -> dict[str, str]:
        pair = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
        return {"authorization": f"Basic {pair}"}

    with serve(create_web_app(SETTINGS, server)) as url:

        def register_over_http(method: str) -> dict[str, Any]:
            response = httpx2.post(
                f"{url}/register",
                json={
                    "redirect_uris": [REDIRECT_URI],
                    "token_endpoint_auth_method": method,
                },
            )
            assert response.status_code == 201, response.text
            client: dict[str, Any] = response.json()
            return client

        def token(
            form: dict[str, str], headers: dict[str, str] | None = None
        ) -> httpx2.Response:
            # An unknown refresh token: an authenticated client gets invalid_grant.
            return httpx2.post(
                f"{url}/token",
                data={"grant_type": "refresh_token", "refresh_token": "x", **form},
                headers=headers,
            )

        post = register_over_http("client_secret_post")
        post_id, post_secret = post["client_id"], post["client_secret"]
        basic_client = register_over_http("client_secret_basic")
        basic_id, basic_secret = (
            basic_client["client_id"],
            basic_client["client_secret"],
        )
        public = register_over_http("none")

        right = token({"client_id": post_id, "client_secret": post_secret})
        # Same length, last character always different from the real one.
        wrong_secret = post_secret[:-1] + ("1" if post_secret.endswith("0") else "0")
        assert wrong_secret != post_secret
        wrong = token({"client_id": post_id, "client_secret": wrong_secret})
        missing = token({"client_id": post_id})
        # The stored hash itself is not a secret that works.
        stored = asyncio.run(provider.load_client(post_id))
        assert stored is not None and stored.secret_hash is not None
        as_hash = token(
            {"client_id": post_id, "client_secret": stored.secret_hash.hex()}
        )
        basic_right = token({}, basic(basic_id, basic_secret))
        basic_wrong = token({}, basic(basic_id, post_secret))
        basic_in_form = token({"client_id": basic_id, "client_secret": basic_secret})
        public_ok = token({"client_id": public["client_id"]})
        unknown = token({"client_id": "unknown", "client_secret": post_secret})
        revoke_right = httpx2.post(
            f"{url}/revoke",
            data={"token": "x", "client_id": post_id, "client_secret": post_secret},
        )
        revoke_wrong = httpx2.post(
            f"{url}/revoke",
            data={"token": "x", "client_id": post_id, "client_secret": basic_secret},
        )

    assert "client_secret" not in public
    for response in (right, basic_right, public_ok):
        assert response.status_code == 400, response.text
        assert response.json()["error"] == "invalid_grant"
    for response in (wrong, missing, as_hash, basic_wrong, basic_in_form, unknown):
        assert response.status_code == 401, response.text
        assert response.json()["error"] == "invalid_client"
    assert revoke_right.status_code == 200, revoke_right.text
    assert revoke_wrong.status_code == 401
    assert revoke_wrong.json()["error"] == "unauthorized_client"
