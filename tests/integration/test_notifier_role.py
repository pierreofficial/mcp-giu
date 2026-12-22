"""The notifier's own Postgres role (T113, T111 F11): `ensure_notifier_role` and
`migrate`, against the Postgres named by DATABASE_URL."""

import asyncio
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, create_engine, delete, insert, select, text
from sqlalchemy.exc import ProgrammingError

from giu_cms_mcp.auth.vault import KeyedHasher, NtHashVault
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.announcements import announcement_versions
from giu_cms_mcp.store.app_role import AppRoleError
from giu_cms_mcp.store.migrate import migrate
from giu_cms_mcp.store.notifications import (
    NOTIFICATION_TABLES,
    NotifyState,
    RunResult,
    Upstream,
    claim_due_checks,
    record_auth_failure,
    record_check,
    record_sent,
    save_fingerprint,
    schedule_check,
    set_notify_state,
)
from giu_cms_mcp.store.notifier_role import ensure_notifier_role
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.settings import read_flag, settings, write_flag
from giu_cms_mcp.store.vault import connections, users, vault_entries

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
DML = {"SELECT", "INSERT", "UPDATE", "DELETE"}
PROBE_SETTING = "t113_probe"
NOTIFIER_TABLES = {table.name for table in NOTIFICATION_TABLES}


def new_password() -> str:
    return secrets.token_hex(16)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
        connection.execute(
            insert(oauth_clients).values(
                client_id="fake-client", metadata={}, created_at=T0
            )
        )
    yield migrated_engine


@pytest.fixture
def role(engine: Engine) -> Iterator[str]:
    name = f"t113_notifier_{uuid.uuid4().hex[:12]}"
    yield name
    with engine.begin() as connection:
        if connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": name}
        ).first():
            connection.exec_driver_sql(f'DROP OWNED BY "{name}"')
            connection.exec_driver_sql(f'DROP ROLE "{name}"')


@pytest.fixture
def notifier(engine: Engine, role: str) -> Iterator[Engine]:
    """An engine logged in as a fresh notifier role."""
    password = new_password()
    with engine.begin() as connection:
        ensure_notifier_role(connection, role, password)
    as_notifier = engine_as(engine, role, password)
    yield as_notifier
    as_notifier.dispose()


def engine_as(admin: Engine, role: str, password: str) -> Engine:
    return create_engine(admin.url.set(username=role, password=password))


def table_privileges(admin: Engine, role: str) -> dict[str, set[str]]:
    """Per table in `public`, the table-wide rights of `role` (not column rights)."""
    with admin.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, p.privilege FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " LEFT JOIN LATERAL (SELECT unnest(ARRAY['SELECT', 'INSERT', 'UPDATE',"
                " 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) AS privilege) p"
                " ON has_table_privilege(:r, c.oid, p.privilege)"
                " WHERE n.nspname = 'public' AND c.relkind = 'r'"
            ),
            {"r": role},
        ).all()
    granted: dict[str, set[str]] = {}
    for table, privilege in rows:
        granted.setdefault(table, set())
        if privilege:
            granted[table].add(privilege)
    return granted


def column_privileges(admin: Engine, role: str, table: str) -> dict[str, set[str]]:
    with admin.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, privilege_type"
                " FROM information_schema.column_privileges"
                " WHERE grantee = :r AND table_name = :t"
            ),
            {"r": role, "t": table},
        ).all()
    granted: dict[str, set[str]] = {}
    for column, privilege in rows:
        granted.setdefault(column, set()).add(privilege)
    return granted


def add_student(engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    user_id, connection_id = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
        connection.execute(
            insert(connections).values(
                id=connection_id,
                user_id=user_id,
                client_id="fake-client",
                created_at=T0,
                last_used_at=T0,
                status="active",
            )
        )
        connection.execute(
            insert(vault_entries).values(
                connection_id=connection_id,
                ciphertext=b"fake-ciphertext",
                nonce=b"0" * 12,
                version=1,
                created_at=T0,
            )
        )
    return user_id, connection_id


def refused(engine: Engine, statement: str) -> None:
    with engine.connect() as connection:
        with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
            connection.execute(text(statement))
        connection.rollback()


def test_the_role_gets_only_the_notification_tables_and_named_columns(
    engine: Engine, notifier: Engine, role: str
) -> None:
    granted = table_privileges(engine, role)

    for table in NOTIFIER_TABLES:
        assert granted.pop(table) == DML, table
    assert granted.pop("announcement_versions") == {"SELECT", "INSERT", "UPDATE"}
    assert granted.pop("settings") == {"SELECT", "INSERT", "UPDATE"}
    # Deleting rows needs no column right; it reads only `connection_id`.
    assert granted.pop("vault_entries") == {"DELETE"}
    # Everything else, including oauth_tokens, jobs, alembic_version and the tables
    # it reaches only by column, has no table-wide right.
    assert {"oauth_tokens", "jobs", "alembic_version", "users"} <= set(granted)
    assert {table: rights for table, rights in granted.items() if rights} == {}

    assert column_privileges(engine, role, "users") == {
        "id": {"SELECT"},
        "grade_access_at": {"SELECT"},
        "rearmed_at": {"SELECT"},
        "last_auth_ok_at": {"SELECT", "UPDATE"},
        "cms_auth_failed_at": {"SELECT", "UPDATE"},
        "portal_auth_failed_at": {"SELECT", "UPDATE"},
        "password_changed_at": {"SELECT", "UPDATE"},
        "notify_state": {"SELECT", "UPDATE"},
    }
    assert column_privileges(engine, role, "connections") == {
        "id": {"SELECT"},
        "user_id": {"SELECT"},
        "status": {"SELECT", "UPDATE"},
        "last_used_at": {"SELECT"},
    }
    assert column_privileges(engine, role, "vault_entries") == {
        "connection_id": {"SELECT"}
    }


def test_the_role_cannot_read_or_change_other_data(
    engine: Engine, notifier: Engine
) -> None:
    add_student(engine)

    for statement in (
        "SELECT * FROM oauth_tokens",
        "SELECT * FROM oauth_clients",
        "SELECT * FROM jobs",
        "SELECT * FROM login_attempts",
        "SELECT * FROM alembic_version",
        "SELECT username_key FROM users",
        "SELECT ciphertext FROM vault_entries",
        "SELECT client_id FROM connections",
        "DELETE FROM oauth_tokens",
        "DELETE FROM jobs",
        "DELETE FROM users",
        "DELETE FROM connections",
        "INSERT INTO users (id) VALUES (gen_random_uuid())",
        "UPDATE users SET username_key = 'x'",
        "UPDATE connections SET last_used_at = now()",
        "UPDATE vault_entries SET ciphertext = 'x'",
        "DELETE FROM settings",
        "DELETE FROM announcement_versions",
        "TRUNCATE notify_sent_log",
        "CREATE TABLE t113_probe (id int)",
        "DROP TABLE notify_sent_log",
        "ALTER TABLE notify_sent_log ADD COLUMN probe int",
    ):
        refused(notifier, statement)


def test_the_role_can_do_the_notifiers_work(engine: Engine, notifier: Engine) -> None:
    user_id, connection_id = add_student(engine)

    with notifier.begin() as connection:
        set_notify_state(connection, user_id, NotifyState.ON)
        schedule_check(connection, user_id, "grades", T0)
        assert [check.user_id for check in claim_due_checks(connection, T0, 10)] == [
            user_id
        ]
        record_check(
            connection, user_id, "grades", RunResult.OK, T0, T0 + timedelta(hours=1)
        )
        save_fingerprint(connection, user_id, "grades", b"i" * 32, b"f" * 32, T0)
        assert record_sent(connection, user_id, b"e" * 32, T0)
        connection.execute(
            insert(announcement_versions).values(
                user_id=user_id,
                course_id=1,
                season_id=1,
                markdown="",
                content_hash=b"h",
                seen_at=T0,
            )
        )
        record_auth_failure(connection, user_id, Upstream.CMS, T0)
    try:
        write_flag(notifier, PROBE_SETTING, True)
        write_flag(notifier, PROBE_SETTING, False)
        assert not read_flag(notifier, PROBE_SETTING)
    finally:
        with engine.begin() as connection:
            connection.execute(delete(settings).where(settings.c.key == PROBE_SETTING))

    # The first CMS 401 ends the student's connections as the tools do (D04).
    hasher = KeyedHasher(Secret(b"integration-test-hmac-key-" * 2))
    assert asyncio.run(NtHashVault(notifier, hasher).invalidate_user(user_id)) == 1
    with engine.connect() as connection:
        assert (
            connection.execute(
                select(connections.c.status).where(connections.c.id == connection_id)
            ).scalar_one()
            == "invalid"
        )
        assert not connection.execute(select(vault_entries)).all()


def test_running_again_takes_back_rights_granted_by_hand(
    engine: Engine, role: str
) -> None:
    with engine.begin() as connection:
        ensure_notifier_role(connection, role, new_password())
        connection.exec_driver_sql(f'GRANT SELECT ON oauth_tokens, jobs TO "{role}"')
        connection.exec_driver_sql(f'GRANT SELECT (username_key) ON users TO "{role}"')
    with engine.begin() as connection:
        ensure_notifier_role(connection, role, new_password())

    granted = table_privileges(engine, role)
    assert granted["oauth_tokens"] == granted["jobs"] == set()
    assert "username_key" not in column_privileges(engine, role, "users")


def test_tables_created_later_are_not_granted(engine: Engine, role: str) -> None:
    with engine.begin() as connection:
        ensure_notifier_role(connection, role, new_password())
        connection.exec_driver_sql("CREATE TABLE t113_later (id serial PRIMARY KEY)")
    try:
        assert table_privileges(engine, role)["t113_later"] == set()
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE t113_later")


def test_a_role_that_is_a_member_of_another_role_is_refused(
    engine: Engine, role: str
) -> None:
    with engine.begin() as connection:
        ensure_notifier_role(connection, role, new_password())
    other = f"{role}_group"
    with engine.begin() as connection:
        connection.exec_driver_sql(f'CREATE ROLE "{other}"')
        connection.exec_driver_sql(f'GRANT "{other}" TO "{role}"')
    try:
        with (
            pytest.raises(AppRoleError, match="member of other roles"),
            engine.begin() as connection,
        ):
            ensure_notifier_role(connection, role, new_password())
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f'DROP ROLE "{other}"')


def test_migrate_sets_up_the_role_from_the_environment(
    engine: Engine, role: str
) -> None:
    password = new_password()
    migrate(engine, {"NOTIFIER_DB_ROLE": role, "NOTIFIER_DB_PASSWORD": password})

    as_notifier = engine_as(engine, role, password)
    try:
        with as_notifier.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() == role
            connection.execute(text("SELECT count(*) FROM notify_sent_log"))
    finally:
        as_notifier.dispose()


def test_migrate_without_a_password_leaves_the_role_alone(
    engine: Engine, role: str
) -> None:
    migrate(engine, {"NOTIFIER_DB_ROLE": role})

    with engine.connect() as connection:
        assert not connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).first()
