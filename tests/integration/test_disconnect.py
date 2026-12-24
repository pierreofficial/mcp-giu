"""Disconnect and data deletion (T057) against the Postgres named by DATABASE_URL."""

import asyncio
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx2
import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms
from hosted_app import NoCredentials, fake_pool_factory, serve
from mcp.server.auth.provider import AccessToken, AuthorizationParams
from mcp.server.mcpserver import Context
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import Engine, create_engine, func, insert, select, text

from giu_cms_mcp.auth.disconnect import Disconnector
from giu_cms_mcp.auth.login_limiter import PostgresLoginLimiter
from giu_cms_mcp.auth.oauth import (
    SCOPE,
    ConnectionGrant,
    GiuAccessToken,
    GiuOAuthProvider,
    new_connection_key,
)
from giu_cms_mcp.auth.vault import KeyedHasher, NtHashVault, VaultEntryNotFound
from giu_cms_mcp.auth.vault_source import VaultCredentialSource
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.config import Secret
from giu_cms_mcp.server import ServerState, user_context
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.notifications import (
    PER_USER_TABLES,
    NotificationSettings,
    NotifierCopy,
    NotifyState,
    Upstream,
    add_link_code,
    link_chat,
    record_auth_failure,
    record_sent,
    save_copy,
    save_fingerprint,
    save_notification_settings,
    save_seen_notification_id,
    schedule_check,
    set_notify_state,
)
from giu_cms_mcp.store.vault import (
    UNUSED_CONNECTION_LIFETIME,
    connections,
    delete_expired_connections,
    users,
)
from giu_cms_mcp.web.app import WebSettings, create_hosted_server, create_web_app
from giu_cms_mcp.web.disconnect import DisconnectPage, add_disconnect_page
from giu_cms_mcp.web.login import DISCONNECT_PATH, CmsCredentialCheck, SignedInStudent

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
REDIRECT_URI = "http://127.0.0.1:33418/callback"
HASHER = KeyedHasher(Secret(b"integration-test-hmac-key-" * 2))
OTHER = "john.doe"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE users, oauth_clients, login_attempts, jobs, file_pages,"
                " files CASCADE"
            )
        )
    yield migrated_engine


@pytest.fixture
def vault(engine: Engine) -> NtHashVault:
    return NtHashVault(engine, HASHER)


@pytest.fixture
def reset() -> list[UUID]:
    """The students whose CMS session was reset, as by `SessionPool.reset`."""
    return []


@pytest.fixture
def disconnector(vault: NtHashVault, reset: list[UUID]) -> Disconnector:
    async def on_disconnected(user_id: UUID) -> None:
        reset.append(user_id)

    return Disconnector(vault, on_disconnected=on_disconnected)


@pytest.fixture
def provider(engine: Engine, disconnector: Disconnector) -> GiuOAuthProvider:
    # As in `web.main`.
    return GiuOAuthProvider(
        engine,
        public_url=SETTINGS.public_url,
        resource_url=SETTINGS.resource_url,
        on_connection_revoked=disconnector.connection_revoked,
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
    username: str = FAKE_USERNAME,
) -> tuple[ConnectionGrant, OAuthToken]:
    """A sign-in on the login page, then the AI app's code exchange."""
    student = SignedInStudent(
        username=Secret(username),
        nt_hash=nt_hash_from_password(Secret(FAKE_PASSWORD)),
        client_id=client.client_id or "",
    )
    grant = asyncio.run(vault.create_connection(student, new_connection_key()))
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
    return grant, asyncio.run(provider.exchange_authorization_code(client, loaded))


def access(provider: GiuOAuthProvider, token: OAuthToken) -> GiuAccessToken | None:
    return asyncio.run(provider.load_access_token(token.access_token))


def opens(vault: NtHashVault, grant: ConnectionGrant) -> bool:
    try:
        asyncio.run(vault.open(grant.connection_id, grant.connection_key))
    except VaultEntryNotFound:
        return False
    return True


def add_shared_file(engine: Engine) -> None:
    """A lecture file in the shared cache, with one page."""
    with engine.begin() as connection:
        file_id = connection.execute(
            insert(files)
            .values(
                url="/Uploads/2617/70/1/fake-lecture-1.pdf",
                course_id=2617,
                season_id=70,
                week_id=1,
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(file_pages).values(file_id=file_id, inner_path="", page_no=1)
        )


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        total: int = connection.execute(
            text(f'SELECT count(*) FROM "{table}"')
        ).scalar_one()
        return total


def rows_mentioning(engine: Engine, values: list[str]) -> dict[str, int]:
    """Per table, how many rows hold any of `values` in any column."""
    found: dict[str, int] = {}
    with engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        ).scalars()
        for table in list(tables):
            rows = connection.execute(
                text(f'SELECT row_to_json(t)::text FROM "{table}" t')
            ).scalars()
            hits = sum(1 for row in rows if any(value in row for value in values))
            if hits:
                found[table] = hits
    return found


def test_disconnecting_one_connection_leaves_the_others_working(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    reset: list[UUID],
) -> None:
    phone, phone_tokens = connect(vault, provider, client)
    laptop, laptop_tokens = connect(vault, provider, client)
    other, other_tokens = connect(vault, provider, client, OTHER)
    loaded = access(provider, phone_tokens)
    assert loaded is not None

    # The AI app on the phone disconnects: it revokes its token at /revoke.
    asyncio.run(provider.revoke_token(loaded))

    assert access(provider, phone_tokens) is None
    refresh = asyncio.run(
        provider.load_refresh_token(client, phone_tokens.refresh_token or "")
    )
    assert refresh is None
    assert not opens(vault, phone)
    with engine.connect() as connection:
        ids = connection.execute(select(connections.c.id)).scalars().all()
        token_connections = connection.execute(
            text("SELECT DISTINCT connection_id FROM oauth_tokens")
        ).scalars()
        assert phone.connection_id not in ids
        assert phone.connection_id not in set(token_connections)
    # The student's other connection and other students keep working.
    assert access(provider, laptop_tokens) is not None and opens(vault, laptop)
    assert access(provider, other_tokens) is not None and opens(vault, other)
    assert asyncio.run(vault.user_id_for(Secret(FAKE_USERNAME))) == phone.user_id
    # The shared CMS session opened with the phone's credentials is dropped.
    assert reset == [phone.user_id]


def test_a_chat_survives_a_restart_until_the_student_disconnects(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    fake_cms: FakeCms,
) -> None:
    _, tokens = connect(vault, provider, client)
    bearer = {
        "accept": "application/json, text/event-stream",
        "authorization": f"Bearer {tokens.access_token}",
    }
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "home", "arguments": {}},
    }

    @contextmanager
    def web() -> Iterator[str]:
        """`mcp-giu web` started again: nothing is shared but the database."""
        own_engine = create_engine(engine.url)
        own_vault = NtHashVault(own_engine, HASHER)
        server = create_hosted_server(
            SETTINGS,
            auth_server_provider=GiuOAuthProvider(
                own_engine,
                public_url=SETTINGS.public_url,
                resource_url=SETTINGS.resource_url,
                on_connection_revoked=own_vault.revoke_connection,
            ),
            source=VaultCredentialSource(own_vault),
            pool_factory=fake_pool_factory(fake_cms),
        )

        @server.tool()
        async def home(ctx: Context[ServerState, Any]) -> str:
            return (await user_context(ctx).cms_get(HOME_PATH)).text

        try:
            with serve(create_web_app(SETTINGS, server)) as url:
                yield url
        finally:
            own_engine.dispose()

    with web() as url:
        started = httpx2.post(
            f"{url}/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
            headers=bearer,
        )
        assert started.status_code == 200
        # An app that connected before T137 still sends the session ID it was given.
        chat = {
            **bearer,
            "mcp-protocol-version": "2025-06-18",
            "mcp-session-id": started.headers.get("mcp-session-id", "a" * 32),
        }
        before = httpx2.post(f"{url}/mcp", json=call, headers=chat)
    with web() as url:
        after = httpx2.post(f"{url}/mcp", json=call, headers=chat)
        revoked = httpx2.post(
            f"{url}/revoke",
            data={
                "token": tokens.access_token,
                "client_id": client.client_id,
                "client_secret": client.client_secret,
            },
        )
        disconnected = httpx2.post(f"{url}/mcp", json=call, headers=chat)

    assert (before.status_code, after.status_code) == (200, 200), after.text
    assert "Fake home page" in before.text
    assert "Fake home page" in after.text
    assert revoked.status_code == 200
    assert disconnected.status_code == 401


@pytest.fixture
def disconnect_site(
    engine: Engine, vault: NtHashVault, disconnector: Disconnector, fake_cms: FakeCms
) -> Iterator[str]:
    page = DisconnectPage(
        public_url=SETTINGS.public_url,
        users=vault,
        disconnector=disconnector,
        check=CmsCredentialCheck(transport=fake_cms),
        limiter=PostgresLoginLimiter(engine, HASHER),
    )
    server = create_hosted_server(
        SETTINGS, token_verifier=_NoTokens(), source=NoCredentials()
    )
    add_disconnect_page(server, page)
    with serve(create_web_app(SETTINGS, server)) as url:
        yield url


class _NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


def disconnect_all(url: str, password: str) -> httpx2.Response:
    with httpx2.Client(base_url=url) as browser:
        form = browser.get(DISCONNECT_PATH).text
        csrf = form.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        return browser.post(
            DISCONNECT_PATH,
            data={"csrf": csrf, "username": FAKE_USERNAME, "password": password},
        )


def attempts(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT outcome FROM login_attempts WHERE username_key = :key"
                    " ORDER BY id"
                ),
                {"key": HASHER.username_key(Secret(FAKE_USERNAME))},
            ).scalars()
        )


def test_a_wrong_password_disconnects_nothing_and_counts_toward_the_limits(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    disconnect_site: str,
    fake_cms: FakeCms,
    reset: list[UUID],
) -> None:
    phone, phone_tokens = connect(vault, provider, client)

    response = disconnect_all(disconnect_site, "Wrong-Passw0rd!")

    assert response.status_code == 200
    assert "Wrong username or password." in response.text
    assert len(fake_cms.authenticate_messages()) == 1
    assert attempts(engine) == ["wrong_credentials"]
    assert access(provider, phone_tokens) is not None and opens(vault, phone)
    assert reset == []


def test_the_disconnect_page_revokes_every_connection(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    disconnect_site: str,
    fake_cms: FakeCms,
    reset: list[UUID],
) -> None:
    devices = [connect(vault, provider, client) for _ in range(2)]
    other, other_tokens = connect(vault, provider, client, OTHER)

    # Works without an AI app: a plain browser and the student's password.
    response = disconnect_all(disconnect_site, FAKE_PASSWORD)

    assert response.status_code == 200
    assert "All devices disconnected. Your stored data is deleted." in response.text
    assert len(fake_cms.authenticate_messages()) == 1
    assert attempts(engine) == ["succeeded"]
    for grant, tokens in devices:
        assert access(provider, tokens) is None
        assert not opens(vault, grant)
    assert asyncio.run(vault.user_id_for(Secret(FAKE_USERNAME))) is None
    assert access(provider, other_tokens) is not None and opens(vault, other)
    assert reset == [devices[0][0].user_id]


def test_after_the_last_connection_no_personal_data_remains(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    add_shared_file(engine)
    shared = {
        "files": count(engine, "files"),
        "file_pages": count(engine, "file_pages"),
    }
    phone, phone_tokens = connect(vault, provider, client)
    laptop, laptop_tokens = connect(vault, provider, client)
    connect(vault, provider, client, OTHER)
    ids = [str(phone.user_id), str(phone.connection_id), str(laptop.connection_id)]
    assert set(rows_mentioning(engine, ids)) >= {
        "users",
        "connections",
        "vault_entries",
        "oauth_tokens",
    }

    for tokens in (phone_tokens, laptop_tokens):
        loaded = access(provider, tokens)
        assert loaded is not None
        asyncio.run(provider.revoke_token(loaded))

    # No row of any table refers to the student or their connections any more.
    assert rows_mentioning(engine, ids) == {}
    with engine.connect() as connection:
        assert (
            connection.execute(
                select(func.count())
                .select_from(users)
                .where(users.c.id == phone.user_id)
            ).scalar()
            == 0
        )
        assert connection.execute(select(func.count()).select_from(users)).scalar() == 1
    # The shared file cache is kept.
    assert {
        "files": count(engine, "files"),
        "file_pages": count(engine, "file_pages"),
    } == shared


def fill_notification_tables(engine: Engine, user_id: UUID) -> None:
    """A row for the student in every notifications table (T113)."""
    now = datetime.now(UTC)
    key = secrets.token_bytes(32)
    with engine.begin() as connection:
        set_notify_state(connection, user_id, NotifyState.ON)
        record_auth_failure(connection, user_id, Upstream.CMS, now)
        link_chat(connection, user_id, 424242, now)
        add_link_code(connection, user_id, secrets.token_bytes(32), now)
        save_notification_settings(connection, user_id, NotificationSettings(), now)
        save_copy(
            connection,
            user_id,
            NotifierCopy(uuid4(), b"c" * 48, b"n" * 12, b"w" * 256, "v1", now),
        )
        schedule_check(connection, user_id, "grades", now)
        save_fingerprint(connection, user_id, "grades", key, key, now)
        save_seen_notification_id(connection, user_id, 7, now)
        record_sent(connection, user_id, key, now)


def test_the_last_disconnect_deletes_the_students_notifications_data(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    grant, tokens = connect(vault, provider, client)
    fill_notification_tables(engine, grant.user_id)
    with engine.connect() as connection:
        for table in PER_USER_TABLES:
            assert connection.execute(
                select(func.count())
                .select_from(table)
                .where(table.c.user_id == grant.user_id)
            ).scalar_one(), table.name

    loaded = access(provider, tokens)
    assert loaded is not None
    asyncio.run(provider.revoke_token(loaded))

    assert rows_mentioning(engine, [str(grant.user_id)]) == {}
    with engine.connect() as connection:
        for table in PER_USER_TABLES:
            assert (
                connection.execute(select(func.count()).select_from(table)).scalar()
                == 0
            ), table.name


def test_every_per_user_table_is_deleted_with_its_user(engine: Engine) -> None:
    """A table that refers to a user or a connection must go with them (P07 R16)."""
    with engine.connect() as connection:
        references = connection.execute(
            text(
                "SELECT conrelid::regclass::text, confrelid::regclass::text,"
                " confdeltype FROM pg_constraint WHERE contype = 'f'"
                " AND confrelid IN ('users'::regclass, 'connections'::regclass)"
            )
        ).all()
        per_user_columns = connection.execute(
            text(
                "SELECT table_name FROM information_schema.columns"
                " WHERE table_schema = 'public'"
                " AND column_name IN ('user_id', 'connection_id')"
                " AND table_name NOT IN ('users', 'connections')"
            )
        ).scalars()
        per_user_tables = set(per_user_columns)

    assert references, "no table refers to users or connections"
    for table, target, on_delete in references:
        assert on_delete == "c", f"{table} -> {target} is not ON DELETE CASCADE"
    assert per_user_tables <= {table for table, _, _ in references} | {"connections"}


def test_connections_unused_for_90_days_expire_with_the_students_data(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    add_shared_file(engine)
    grant, _ = connect(vault, provider, client)
    now = datetime.now(UTC)

    almost = now + UNUSED_CONNECTION_LIFETIME - timedelta(hours=2)
    assert delete_expired_connections(engine, almost) == 0
    assert asyncio.run(vault.user_id_for(Secret(FAKE_USERNAME))) == grant.user_id

    later = now + UNUSED_CONNECTION_LIFETIME + timedelta(hours=1)
    assert delete_expired_connections(engine, later) == 1
    assert asyncio.run(vault.user_id_for(Secret(FAKE_USERNAME))) is None
    assert rows_mentioning(engine, [str(grant.user_id)]) == {}
    assert count(engine, "files") == count(engine, "file_pages") == 1
