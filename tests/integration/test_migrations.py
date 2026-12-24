"""Migrations against the Postgres named by DATABASE_URL."""

import psycopg
import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from giu_cms_mcp.store.migrate import (
    alembic_config,
    current_revision,
    head_revision,
    upgrade_to_head,
)
from giu_cms_mcp.store.notifications import NOTIFICATION_TABLES

SCHEMA_SNAPSHOT = text(
    "SELECT table_schema, table_name FROM information_schema.tables"
    " WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
    " ORDER BY 1, 2"
)


def test_database_is_migrated_to_head(migrated_engine: Engine) -> None:
    assert current_revision(migrated_engine) == head_revision()


def test_upgrading_again_is_a_no_op(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        tables_before = connection.execute(SCHEMA_SNAPSHOT).all()
        versions_before = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).all()

    upgrade_to_head(migrated_engine)

    with migrated_engine.connect() as connection:
        assert connection.execute(SCHEMA_SNAPSHOT).all() == tables_before
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).all()
            == versions_before
        )


def test_connection_uses_psycopg3(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1
        assert isinstance(connection.connection.driver_connection, psycopg.Connection)


def test_sql_errors_hide_bound_parameters(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection, pytest.raises(DBAPIError) as excinfo:
        connection.execute(
            text("SELECT :value FROM table_that_does_not_exist"),
            {"value": "fake-secret-parameter"},
        )
    assert "fake-secret-parameter" not in str(excinfo.value)


def downgrade_to(engine: Engine, revision: str) -> None:
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)


def notifications_schema(engine: Engine) -> tuple[list[str], list[str]]:
    """The notification tables that exist, and the notifications columns of users."""
    with engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'public' AND table_name = ANY(:names)"
                " ORDER BY 1"
            ),
            {"names": [table.name for table in NOTIFICATION_TABLES]},
        ).scalars()
        columns = connection.execute(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND table_name = 'users'"
                " AND (column_name LIKE '%auth%' OR column_name LIKE 'notify%'"
                " OR column_name = 'password_changed_at') ORDER BY 1"
            )
        ).scalars()
        return list(tables), list(columns)


def test_the_notifications_migration_downgrades_and_upgrades_cleanly(
    migrated_engine: Engine,
) -> None:
    at_head = notifications_schema(migrated_engine)
    assert len(at_head[0]) == len(NOTIFICATION_TABLES)
    assert at_head[1] == [
        "cms_auth_failed_at",
        "last_auth_ok_at",
        "notify_state",
        "password_changed_at",
        "portal_auth_failed_at",
    ]
    try:
        downgrade_to(migrated_engine, "0018")
        assert current_revision(migrated_engine) == "0018"
        assert notifications_schema(migrated_engine) == ([], [])
    finally:
        upgrade_to_head(migrated_engine)
    assert current_revision(migrated_engine) == head_revision()
    assert notifications_schema(migrated_engine) == at_head


def show_grade_values_column(engine: Engine) -> tuple[str, str, str] | None:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT data_type, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = 'public'"
                " AND table_name = 'notification_settings'"
                " AND column_name = 'show_grade_values'"
            )
        ).one_or_none()
    return None if row is None else (row[0], row[1], row[2])


def test_the_grade_values_migration_downgrades_and_upgrades_cleanly(
    migrated_engine: Engine,
) -> None:
    assert show_grade_values_column(migrated_engine) == ("boolean", "NO", "false")
    try:
        downgrade_to(migrated_engine, "0022")
        assert show_grade_values_column(migrated_engine) is None
    finally:
        upgrade_to_head(migrated_engine)
    assert show_grade_values_column(migrated_engine) == ("boolean", "NO", "false")


def extraction_columns(engine: Engine) -> list[tuple[str, str, str]]:
    """The columns of migration 0024: name, whether they can be null, default."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = 'public'"
                " AND (table_name, column_name) IN"
                " (('files', 'extraction_version'), ('file_pages', 'has_formula'))"
                " ORDER BY 1"
            )
        )
        return [(row[0], row[1], row[2]) for row in rows]


def test_the_extraction_version_migration_downgrades_and_upgrades_cleanly(
    migrated_engine: Engine,
) -> None:
    at_head = [
        ("extraction_version", "NO", "'0'::smallint"),
        ("has_formula", "NO", "false"),
    ]
    assert extraction_columns(migrated_engine) == at_head
    try:
        downgrade_to(migrated_engine, "0023")
        assert extraction_columns(migrated_engine) == []
    finally:
        upgrade_to_head(migrated_engine)
    assert extraction_columns(migrated_engine) == at_head
