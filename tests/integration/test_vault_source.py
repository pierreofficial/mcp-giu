"""Hosted user context (T056) with the real vault and OAuth tokens."""

import asyncio
import secrets
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms
from mcp.server.auth.provider import AccessToken, AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl
from sqlalchemy import Engine, select, text

from giu_cms_mcp.auth.oauth import (
    SCOPE,
    ConnectionGrant,
    GiuAccessToken,
    GiuOAuthProvider,
    new_connection_key,
)
from giu_cms_mcp.auth.vault import ConnectionStatus, KeyedHasher, NtHashVault
from giu_cms_mcp.auth.vault_source import VaultCredentialSource
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.vault import connections, vault_entries
from giu_cms_mcp.web.app import WebSettings
from giu_cms_mcp.web.login import SignedInStudent

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
REDIRECT_URI = "http://127.0.0.1:33418/callback"
HMAC_KEY = Secret(b"integration-test-hmac-key-" * 2)
NEW_PASSWORD = "Changed-Passw0rd!"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
    yield migrated_engine


@pytest.fixture
def vault(engine: Engine) -> NtHashVault:
    return NtHashVault(engine, KeyedHasher(HMAC_KEY))


@pytest.fixture
def provider(engine: Engine, vault: NtHashVault) -> GiuOAuthProvider:
    return GiuOAuthProvider(
        engine,
        public_url=SETTINGS.public_url,
        resource_url=SETTINGS.resource_url,
        on_connection_revoked=vault.revoke_connection,
    )


@pytest.fixture
def client(provider: GiuOAuthProvider) -> OAuthClientInformationFull:
    client = OAuthClientInformationFull(
        client_id=secrets.token_hex(8),
        client_secret=secrets.token_hex(32),
        redirect_uris=[AnyUrl(REDIRECT_URI)],
        token_endpoint_auth_method="client_secret_post",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        scope=SCOPE,
    )
    asyncio.run(provider.register_client(client))
    return client


def connect(
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    password: str = FAKE_PASSWORD,
) -> tuple[ConnectionGrant, GiuAccessToken]:
    """Sign in on the login page, then exchange the code as the AI app would."""
    signed_in = SignedInStudent(
        username=Secret(FAKE_USERNAME),
        nt_hash=nt_hash_from_password(Secret(password)),
        client_id=client.client_id or "",
    )
    grant = asyncio.run(vault.create_connection(signed_in, new_connection_key()))
    params = AuthorizationParams(
        state="state-1",
        scopes=[SCOPE],
        code_challenge="c" * 43,
        redirect_uri=AnyUrl(REDIRECT_URI),
        redirect_uri_provided_explicitly=True,
        resource=SETTINGS.resource_url,
    )
    login_url = asyncio.run(provider.authorize(client, params))
    request_id = parse_qs(urlsplit(login_url).query)["request"][0]
    redirect = asyncio.run(provider.complete_authorization(request_id, grant))
    code = parse_qs(urlsplit(redirect).query)["code"][0]
    loaded = asyncio.run(provider.load_authorization_code(client, code))
    assert loaded is not None
    tokens = asyncio.run(provider.exchange_authorization_code(client, loaded))
    token = asyncio.run(provider.load_access_token(tokens.access_token))
    assert isinstance(token, GiuAccessToken)
    return grant, token


class Requests:
    """Runs pool calls as the connection of one access token at a time."""

    def __init__(self, vault: NtHashVault, fake_cms: FakeCms) -> None:
        self.token: AccessToken | None = None

        def factory(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        source = VaultCredentialSource(vault, access_token=lambda: self.token)
        self.pool = SessionPool(source, client_factory=factory)

    def get(self, token: GiuAccessToken) -> str:
        self.token = token
        assert token.subject
        return asyncio.run(self.pool.get(token.subject, HOME_PATH)).text


def statuses(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(select(connections.c.status)).scalars())


def test_connections_share_a_session_and_the_first_401_ends_them_all(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    fake_cms: FakeCms,
) -> None:
    _, laptop = connect(vault, provider, client)
    _, phone = connect(vault, provider, client)
    requests = Requests(vault, fake_cms)

    for token in (laptop, phone, laptop):
        assert "Fake home page" in requests.get(token)
    assert len(fake_cms.authenticate_messages()) == 1

    # The student changes their password; the CMS drops the session.
    fake_cms._nt_hash = bytes.fromhex(
        nt_hash_from_password(Secret(NEW_PASSWORD)).get_secret_value()
    )
    fake_cms.authenticated = False
    with pytest.raises(CmsAuthError):
        requests.get(phone)
    sent = len(fake_cms.requests)

    assert statuses(engine) == [ConnectionStatus.INVALID] * 2
    with engine.connect() as connection:
        assert not connection.execute(select(vault_entries.c.connection_id)).all()
    for token in (laptop, phone):
        with pytest.raises(CmsAuthError):
            requests.get(token)
    assert len(fake_cms.requests) == sent
    assert len(fake_cms.authenticate_messages()) == 2

    # Reconnecting with the new password and resetting the pool works again.
    _, new = connect(vault, provider, client, NEW_PASSWORD)
    assert new.subject == laptop.subject
    asyncio.run(requests.pool.reset(new.subject or ""))
    assert "Fake home page" in requests.get(new)
    assert "Fake home page" in requests.get(new)
    assert len(fake_cms.authenticate_messages()) == 3
