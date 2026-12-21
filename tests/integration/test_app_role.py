"""The app's DML-only Postgres role (T066 F3): `ensure_app_role` and `migrate`."""

import secrets
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from giu_cms_mcp.store.app_role import (
    ensure_app_role,
)
from giu_cms_mcp.store.migrate import migrate

pytestmark = pytest.mark.usefixtures("migrated_engine")


def new_password() -> str:
    return secrets.token_hex(16)


@pytest.fixture
def role(migrated_engine: Engine) -> Iterator[str]:
    name = f"t066_app_{uuid.uuid4().hex[:12]}"
    yield name
    with migrated_engine.begin() as connection:
        if connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": name}
        ).first():
            connection.exec_driver_sql(f'DROP OWNED BY "{name}"')
            connection.exec_driver_sql(f'DROP ROLE "{name}"')


def engine_as(admin: Engine, role: str, password: str) -> Engine:
    url = admin.url.set(username=role, password=password)
    return create_engine(url)


def privileges(admin: Engine, role: str) -> dict[str, set[str]]:
    with admin.connect() as connection:
        tables = inspect(connection).get_table_names(schema="public")
        return {
            table: {
                privilege
                for privilege in (
                    "SELECT",
                    "INSERT",
                    "UPDATE",
                    "DELETE",
                    "TRUNCATE",
                    "REFERENCES",
                    "TRIGGER",
                )
                if connection.execute(
                    text("SELECT has_table_privilege(:r, :t, :p)"),
                    {"r": role, "t": f"public.{table}", "p": privilege},
                ).scalar_one()
            }
            for table in tables
        }


def test_the_role_can_change_rows_but_not_the_schema(
    migrated_engine: Engine, role: str
) -> None:
    password = new_password()
    with migrated_engine.begin() as connection:
        ensure_app_role(connection, role, password)

    granted = privileges(migrated_engine, role)
    assert granted.pop("alembic_version") == set()
    assert granted, "the migrations create tables"
    assert all(p == {"SELECT", "INSERT", "UPDATE", "DELETE"} for p in granted.values())

    app = engine_as(migrated_engine, role, password)
    try:
        with app.connect() as connection:
            for table in granted:
                connection.execute(text(f'SELECT count(*) FROM "{table}"'))
            # Transaction-level advisory locks need no grant (the login limiter,
            # downloads and renders use them).
            connection.execute(text("SELECT pg_advisory_xact_lock(1)"))
            connection.rollback()
            for statement in (
                "CREATE TABLE t066_probe (id int)",
                f'TRUNCATE "{next(iter(granted))}"',
                "SELECT * FROM alembic_version",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        app.dispose()


def test_running_again_changes_the_password_and_keeps_the_grants(
    migrated_engine: Engine, role: str
) -> None:
    old, new = new_password(), new_password()
    with migrated_engine.begin() as connection:
        ensure_app_role(connection, role, old)
    with migrated_engine.begin() as connection:
        ensure_app_role(connection, role, new)

    with (
        pytest.raises(OperationalError, match="password authentication failed"),
        engine_as(migrated_engine, role, old).connect(),
    ):
        pass
    app = engine_as(migrated_engine, role, new)
    try:
        with app.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() == role
    finally:
        app.dispose()
    assert privileges(migrated_engine, role)["alembic_version"] == set()


def test_tables_created_later_by_the_admin_are_granted(
    migrated_engine: Engine, role: str
) -> None:
    with migrated_engine.begin() as connection:
        ensure_app_role(connection, role, new_password())
        connection.exec_driver_sql("CREATE TABLE t066_later (id serial PRIMARY KEY)")
    try:
        granted = privileges(migrated_engine, role)["t066_later"]
        assert granted == {"SELECT", "INSERT", "UPDATE", "DELETE"}
        with migrated_engine.connect() as connection:
            assert connection.execute(
                text("SELECT has_sequence_privilege(:r, 't066_later_id_seq', 'USAGE')"),
                {"r": role},
            ).scalar_one()
    finally:
        with migrated_engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE t066_later")


def test_migrate_sets_up_the_role_from_the_environment(
    migrated_engine: Engine, role: str
) -> None:
    password = new_password()
    migrate(migrated_engine, {"APP_DB_ROLE": role, "APP_DB_PASSWORD": password})

    app = engine_as(migrated_engine, role, password)
    try:
        with app.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() == role
    finally:
        app.dispose()


def test_migrate_without_a_password_leaves_roles_alone(
    migrated_engine: Engine, role: str
) -> None:
    migrate(migrated_engine, {"APP_DB_ROLE": role})

    with migrated_engine.connect() as connection:
        assert not connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).first()
