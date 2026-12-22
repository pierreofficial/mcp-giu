"""The NT-hash vault (T054) against the Postgres named by DATABASE_URL."""

import asyncio
import base64
import dataclasses
import secrets
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from alembic import command
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import Engine, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    seal_copy,
    write_pending_copy,
)
from giu_cms_mcp.auth.oauth import (
    SCOPE,
    ConnectionGrant,
    GiuOAuthProvider,
    new_connection_key,
)
from giu_cms_mcp.auth.vault import (
    LAST_USED_RESOLUTION,
    ConnectionInvalid,
    ConnectionStatus,
    KeyedHasher,
    NtHashVault,
    VaultEntryNotFound,
    VaultKeyMismatch,
)
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.cache import UserCache
from giu_cms_mcp.store.grade_access import (
    GRADES_TTL,
    MIDTERM_RESULTS_KEY,
    GradeAccess,
    LocalGradeAccess,
)
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head
from giu_cms_mcp.store.notifications import (
    NotifyState,
    Upstream,
    get_auth_health,
    link_chat,
    load_copy,
    set_notify_state,
)
from giu_cms_mcp.store.vault import (
    UNUSED_CONNECTION_LIFETIME,
    connections,
    users,
    vault_entries,
)
from giu_cms_mcp.web.app import WebSettings
from giu_cms_mcp.web.login import SignedInStudent

SETTINGS = WebSettings()
REDIRECT_URI = "http://127.0.0.1:33418/callback"
HMAC_KEY = Secret(b"integration-test-hmac-key-" * 2)
USERNAME = "Jane.Doe-T054"
PASSWORD = "Vault-Test-Passw0rd!"


class FakeClock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta.total_seconds()


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
    yield migrated_engine


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def vault(engine: Engine, clock: FakeClock) -> NtHashVault:
    return NtHashVault(engine, KeyedHasher(HMAC_KEY), clock=clock)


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


def student(
    client: OAuthClientInformationFull,
    username: str = USERNAME,
    password: str = PASSWORD,
) -> SignedInStudent:
    return SignedInStudent(
        username=Secret(username),
        nt_hash=nt_hash_from_password(Secret(password)),
        client_id=client.client_id or "",
    )


def create(
    vault: NtHashVault, client: OAuthClientInformationFull, username: str = USERNAME
) -> ConnectionGrant:
    return asyncio.run(
        vault.create_connection(student(client, username), new_connection_key())
    )


def issue_tokens(
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    grant: ConnectionGrant,
) -> OAuthToken:
    """The authorization the login page completes, then the AI app's code exchange."""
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
    return asyncio.run(provider.exchange_authorization_code(client, loaded))


def open_entry(vault: NtHashVault, grant: ConnectionGrant) -> tuple[str, str]:
    credentials = asyncio.run(vault.open(grant.connection_id, grant.connection_key))
    return (
        credentials.username.get_secret_value(),
        credentials.nt_hash.get_secret_value(),
    )


def dump_database(engine: Engine) -> str:
    """Every row of every table, as JSON (bytea as `\\x` hex)."""
    with engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        ).scalars()
        return "\n".join(
            connection.execute(
                text(
                    "SELECT coalesce(string_agg(row_to_json(t)::text, ''), '')"
                    f' FROM "{table}" t'
                )
            ).scalar_one()
            for table in list(tables)
        )


def test_migration_creates_the_identity_and_vault_tables(engine: Engine) -> None:
    schema = inspect(engine)
    assert {c["name"] for c in schema.get_columns("users")} == {
        "id",
        "username_key",
        "created_at",
        "last_seen_at",
        "grade_access_at",
        "last_auth_ok_at",
        "cms_auth_failed_at",
        "portal_auth_failed_at",
        "password_changed_at",
        "notify_state",
        "rearmed_at",
    }
    assert {c["name"] for c in schema.get_columns("connections")} == {
        "id",
        "user_id",
        "client_id",
        "created_at",
        "last_used_at",
        "status",
    }
    assert {c["name"] for c in schema.get_columns("vault_entries")} == {
        "connection_id",
        "ciphertext",
        "nonce",
        "version",
        "created_at",
    }
    foreign_keys = {
        (fk["referred_table"], tuple(fk["constrained_columns"])): fk["options"].get(
            "ondelete"
        )
        for table in ("connections", "vault_entries")
        for fk in schema.get_foreign_keys(table)
    }
    assert foreign_keys == {
        ("users", ("user_id",)): "CASCADE",
        ("oauth_clients", ("client_id",)): "CASCADE",
        ("connections", ("connection_id",)): "CASCADE",
    }


def test_downgrade_removes_the_tables_and_upgrade_restores_them(
    engine: Engine,
) -> None:
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0004")
        schema = inspect(engine)
        assert not schema.has_table("vault_entries")
        assert not schema.has_table("connections")
        assert not schema.has_table("users")
        assert schema.has_table("oauth_tokens")
    finally:
        upgrade_to_head(engine)
    assert inspect(engine).has_table("vault_entries")


def test_the_database_holds_no_password_nt_hash_key_or_username(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    first, second = create(vault, client), create(vault, client, USERNAME.upper())
    issue_tokens(provider, client, first)
    issue_tokens(provider, client, second)

    stored = dump_database(engine)

    nt_hash = nt_hash_from_password(Secret(PASSWORD)).get_secret_value()
    assert "username" not in {
        c["name"]
        for t in inspect(engine).get_table_names()
        for c in inspect(engine).get_columns(t)
    }
    hex_only = stored.replace("\\\\x", "").lower()
    for grant in (first, second):
        key = grant.connection_key.get_secret_value()
        assert key.hex() not in hex_only
        assert base64.urlsafe_b64encode(key).rstrip(b"=").decode() not in stored
        assert base64.b64encode(key).decode() not in stored
    assert PASSWORD not in stored
    assert PASSWORD.encode().hex() not in hex_only
    assert nt_hash.lower() not in stored.lower()
    assert USERNAME.lower() not in stored.lower()
    assert USERNAME.lower().encode().hex() not in hex_only
    assert USERNAME.encode().hex() not in hex_only
    # The rows exist: the check above isn't vacuous.
    with engine.connect() as connection:
        assert connection.execute(select(vault_entries.c.connection_id)).all()


def test_a_token_decrypts_its_own_entry_only(
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    jane = create(vault, client)
    john = create(vault, client, "john.doe")
    token = issue_tokens(provider, client, jane)
    loaded = asyncio.run(provider.load_access_token(token.access_token))
    assert loaded is not None

    # What T056 does with each request's token.
    credentials = asyncio.run(vault.open(loaded.connection_id, loaded.connection_key))
    assert credentials.username.get_secret_value() == USERNAME
    assert credentials.nt_hash.get_secret_value() == (
        nt_hash_from_password(Secret(PASSWORD)).get_secret_value()
    )
    assert open_entry(vault, john)[0] == "john.doe"

    with pytest.raises(VaultKeyMismatch) as excinfo:
        asyncio.run(vault.open(john.connection_id, loaded.connection_key))
    with pytest.raises(VaultKeyMismatch):
        asyncio.run(vault.open(jane.connection_id, john.connection_key))
    with pytest.raises(VaultKeyMismatch):
        asyncio.run(vault.open(jane.connection_id, Secret(b"short")))
    assert USERNAME not in str(excinfo.value)


def test_an_entry_moved_to_another_connection_does_not_open(
    engine: Engine, vault: NtHashVault, client: OAuthClientInformationFull
) -> None:
    first, second = create(vault, client), create(vault, client)
    with engine.begin() as connection:
        row = connection.execute(
            select(vault_entries.c.nonce, vault_entries.c.ciphertext).where(
                vault_entries.c.connection_id == first.connection_id
            )
        ).one()
        connection.execute(
            update(vault_entries)
            .where(vault_entries.c.connection_id == second.connection_id)
            .values(nonce=row.nonce, ciphertext=row.ciphertext)
        )

    # The first connection's key matches the moved ciphertext, but not the row.
    with pytest.raises(VaultKeyMismatch):
        asyncio.run(vault.open(second.connection_id, first.connection_key))
    assert open_entry(vault, first)[0] == USERNAME


def test_two_connections_of_a_student_have_one_user_and_different_keys(
    engine: Engine, vault: NtHashVault, client: OAuthClientInformationFull
) -> None:
    first = create(vault, client)
    second = create(vault, client, f" {USERNAME.lower()} ")

    assert first.user_id == second.user_id
    assert first.connection_id != second.connection_id
    assert (
        first.connection_key.get_secret_value()
        != second.connection_key.get_secret_value()
    )
    assert open_entry(vault, first)[0] == USERNAME
    assert open_entry(vault, second)[0] == f" {USERNAME.lower()} "
    with engine.connect() as connection:
        assert connection.execute(select(users.c.id)).scalars().all() == [first.user_id]
        entries = connection.execute(select(vault_entries.c.ciphertext)).all()
    assert len({entry.ciphertext for entry in entries}) == 2
    assert asyncio.run(vault.user_id_for(Secret(USERNAME.upper()))) == first.user_id
    assert asyncio.run(vault.user_id_for(Secret("someone.else"))) is None


def test_an_unknown_or_revoked_connection_has_no_entry(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    grant = create(vault, client)
    token = issue_tokens(provider, client, grant)
    loaded = asyncio.run(provider.load_access_token(token.access_token))
    assert loaded is not None

    with pytest.raises(VaultEntryNotFound):
        asyncio.run(vault.open(uuid4(), grant.connection_key))

    # Revoking the token revokes the connection through `on_connection_revoked`.
    asyncio.run(provider.revoke_token(loaded))

    with pytest.raises(VaultEntryNotFound):
        asyncio.run(vault.open(grant.connection_id, grant.connection_key))
    with engine.connect() as connection:
        status = connection.execute(
            select(connections.c.status).where(connections.c.id == grant.connection_id)
        ).scalar_one()
        assert status == ConnectionStatus.REVOKED
        assert not connection.execute(select(vault_entries.c.connection_id)).all()


def test_invalidating_a_user_ends_all_their_connections_only(
    engine: Engine, vault: NtHashVault, client: OAuthClientInformationFull
) -> None:
    first, second = create(vault, client), create(vault, client)
    other = create(vault, client, "john.doe")

    assert asyncio.run(vault.invalidate_user(first.user_id)) == 2

    for grant in (first, second):
        with pytest.raises(ConnectionInvalid):
            asyncio.run(vault.open(grant.connection_id, grant.connection_key))
    assert open_entry(vault, other)[0] == "john.doe"
    with engine.connect() as connection:
        remaining = connection.execute(select(vault_entries.c.connection_id)).scalars()
        assert list(remaining) == [other.connection_id]
    assert asyncio.run(vault.invalidate_user(first.user_id)) == 0
    # Signing in again gives a working connection for the same user.
    again = create(vault, client)
    assert again.user_id == first.user_id
    assert open_entry(vault, again)[0] == USERNAME


def notifications_copy(engine: Engine, user_id: UUID) -> None:
    """Turn notifications on for the student, with Telegram linked (T114)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    copy = seal_copy(
        CmsCredentials(Secret(USERNAME), Secret("0" * 32)),
        user_id,
        NotifierPublicKey("v1", key.public_key()),
        datetime.now(UTC),
    )
    with engine.begin() as connection:
        chat_id = user_id.int % 10**12 + 1
        link_chat(connection, user_id, chat_id, datetime.now(UTC))
        assert write_pending_copy(connection, user_id, copy)
        set_notify_state(connection, user_id, NotifyState.ON)


@pytest.mark.parametrize("upstream", [Upstream.CMS, Upstream.PORTAL])
def test_a_401_deletes_the_notifications_copy_and_signing_in_clears_the_flag(
    engine: Engine,
    vault: NtHashVault,
    client: OAuthClientInformationFull,
    upstream: Upstream,
) -> None:
    """D18 decision 2.3: a CMS 401 (`invalidate_user`) or a portal 401
    (`portal_refused`) deletes the copy in the same transaction."""
    grant = create(vault, client)
    notifications_copy(engine, grant.user_id)

    if upstream is Upstream.CMS:
        asyncio.run(vault.invalidate_user(grant.user_id))
    else:
        asyncio.run(vault.portal_refused(grant.user_id))

    with engine.connect() as connection:
        assert load_copy(connection, grant.user_id) is None
        health = get_auth_health(connection, grant.user_id)
        assert health is not None
        assert health.notify_state is NotifyState.AUTH_STOPPED
        assert not health.may_log_in(upstream)
    # A portal 401 leaves the connection working for the CMS (T088).
    if upstream is Upstream.PORTAL:
        assert open_entry(vault, grant)[0] == USERNAME

    create(vault, client)
    with engine.connect() as connection:
        health = get_auth_health(connection, grant.user_id)
        assert health is not None
        assert health.may_log_in(Upstream.CMS) and health.may_log_in(Upstream.PORTAL)


def test_disconnecting_or_going_unused_deletes_the_notifications_copy(
    engine: Engine,
    vault: NtHashVault,
    client: OAuthClientInformationFull,
    clock: FakeClock,
) -> None:
    """D18 decision 1.4: the last connection deleted, "disconnect all devices" and
    90 days unused each delete the user, and so the copy (ON DELETE CASCADE)."""
    disconnected = create(vault, client)
    everywhere = create(vault, client, "john.doe")
    unused = create(vault, client, "rita.unused")
    for grant in (disconnected, everywhere, unused):
        notifications_copy(engine, grant.user_id)

    def copies() -> set[UUID]:
        with engine.connect() as connection:
            return set(
                connection.execute(text("SELECT user_id FROM notifier_vault")).scalars()
            )

    assert asyncio.run(vault.delete_connection(disconnected.connection_id))
    assert copies() == {everywhere.user_id, unused.user_id}
    assert asyncio.run(vault.delete_user(everywhere.user_id))
    assert copies() == {unused.user_id}
    clock.advance(UNUSED_CONNECTION_LIFETIME)
    assert asyncio.run(vault.delete_unused()) == 1
    assert copies() == set()


def test_deleting_the_last_connection_deletes_the_user(
    engine: Engine, vault: NtHashVault, client: OAuthClientInformationFull
) -> None:
    first, second = create(vault, client), create(vault, client)

    asyncio.run(vault.discard_connection(first))
    assert asyncio.run(vault.user_id_for(Secret(USERNAME))) == first.user_id
    with pytest.raises(VaultEntryNotFound):
        asyncio.run(vault.open(first.connection_id, first.connection_key))

    assert asyncio.run(vault.delete_connection(second.connection_id))
    assert not asyncio.run(vault.delete_connection(second.connection_id))
    assert asyncio.run(vault.user_id_for(Secret(USERNAME))) is None


def test_deleting_a_user_deletes_their_connections_entries_and_tokens(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    grant = create(vault, client)
    other = create(vault, client, "john.doe")
    issue_tokens(provider, client, grant)
    other_tokens = issue_tokens(provider, client, other)

    assert asyncio.run(vault.delete_user(grant.user_id))

    with engine.connect() as connection:
        assert connection.execute(select(connections.c.id)).scalars().all() == [
            other.connection_id
        ]
        assert connection.execute(
            text("SELECT DISTINCT connection_id FROM oauth_tokens")
        ).scalars().all() == [other.connection_id]
    assert asyncio.run(provider.load_access_token(other_tokens.access_token))
    assert not asyncio.run(vault.delete_user(grant.user_id))


def test_a_token_must_belong_to_a_connection_of_its_user(
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
) -> None:
    jane = create(vault, client)
    john = create(vault, client, "john.doe")
    forged = ConnectionGrant(jane.connection_id, john.user_id, jane.connection_key)

    with pytest.raises(IntegrityError):
        issue_tokens(provider, client, forged)


def test_unused_and_ended_connections_are_deleted_at_sign_in(
    engine: Engine,
    vault: NtHashVault,
    provider: GiuOAuthProvider,
    client: OAuthClientInformationFull,
    clock: FakeClock,
) -> None:
    used = create(vault, client)
    unused = create(vault, client, "john.doe")
    revoked = create(vault, client, "rita.revoked")
    revoked_token = issue_tokens(provider, client, revoked)
    loaded = asyncio.run(provider.load_access_token(revoked_token.access_token))
    assert loaded is not None
    asyncio.run(provider.revoke_token(loaded))

    # A revoked connection without live tokens goes at the next sign-in.
    create(vault, client, "next.student")
    assert asyncio.run(vault.user_id_for(Secret("rita.revoked"))) is None

    clock.advance(UNUSED_CONNECTION_LIFETIME - LAST_USED_RESOLUTION)
    open_entry(vault, used)  # Recorded as used now.
    clock.advance(LAST_USED_RESOLUTION)

    assert asyncio.run(vault.delete_unused()) == 2

    assert open_entry(vault, used)[0] == USERNAME
    with pytest.raises(VaultEntryNotFound):
        asyncio.run(vault.open(unused.connection_id, unused.connection_key))
    assert asyncio.run(vault.user_id_for(Secret("john.doe"))) is None
    assert asyncio.run(vault.user_id_for(Secret("next.student"))) is None
    with engine.connect() as connection:
        assert connection.execute(select(users.c.id)).scalars().all() == [used.user_id]


def test_opening_records_use_at_most_hourly(
    engine: Engine,
    vault: NtHashVault,
    client: OAuthClientInformationFull,
    clock: FakeClock,
) -> None:
    grant = create(vault, client)

    def last_used() -> float:
        with engine.connect() as connection:
            value = connection.execute(
                select(connections.c.last_used_at).where(
                    connections.c.id == grant.connection_id
                )
            ).scalar_one()
        return float(value.timestamp())

    created = last_used()
    clock.advance(LAST_USED_RESOLUTION / 2)
    open_entry(vault, grant)
    assert last_used() == created

    clock.advance(LAST_USED_RESOLUTION / 2)
    open_entry(vault, grant)
    assert last_used() == pytest.approx(clock.now)


def test_each_sign_in_sets_grade_access_and_turning_it_off_deletes_cached_grades(
    engine: Engine, vault: NtHashVault, client: OAuthClientInformationFull
) -> None:
    def sign_in(username: str = USERNAME, *, grade_access: bool) -> str:
        signed_in = dataclasses.replace(
            student(client, username), grade_access=grade_access
        )
        grant = asyncio.run(vault.create_connection(signed_in, new_connection_key()))
        return str(grant.user_id)

    access = GradeAccess(engine)
    cache = UserCache(engine)
    user = sign_in(grade_access=False)
    assert not access.has_grade_access(user)

    assert sign_in(grade_access=True) == user
    assert access.has_grade_access(user)
    other = sign_in("other.student", grade_access=True)
    for user_id in (user, other):
        cache.put(user_id, MIDTERM_RESULTS_KEY, [], GRADES_TTL)
        cache.put(user_id, "courses", [], GRADES_TTL)

    # The latest sign-in decides, for every connection of the student.
    assert sign_in(grade_access=False) == user
    assert not access.has_grade_access(user)
    assert cache.get(user, MIDTERM_RESULTS_KEY) is None
    assert cache.get(user, "courses") is not None
    assert access.has_grade_access(other)
    assert cache.get(other, MIDTERM_RESULTS_KEY) is not None
    assert not access.has_grade_access(str(uuid4()))


def test_dev_mode_grade_access_off_deletes_the_local_users_cached_grades(
    engine: Engine,
) -> None:
    local = uuid4()
    cache = UserCache(engine, local_user=local)
    cache.put("dev", MIDTERM_RESULTS_KEY, [], GRADES_TTL)
    cache.put("dev", "courses", [], GRADES_TTL)

    assert LocalGradeAccess(engine, local_user=local, on=True).has_grade_access("dev")
    assert cache.get("dev", MIDTERM_RESULTS_KEY) is not None

    assert not LocalGradeAccess(engine, local_user=local, on=False).has_grade_access(
        "dev"
    )
    assert cache.get("dev", MIDTERM_RESULTS_KEY) is None
    assert cache.get("dev", "courses") is not None
