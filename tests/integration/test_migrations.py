"""Migrations against the Postgres named by DATABASE_URL."""

import psycopg
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from giu_cms_mcp.store.migrate import current_revision, head_revision, upgrade_to_head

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
