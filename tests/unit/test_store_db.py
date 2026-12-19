"""Database URL handling and the migration scripts, without a database."""

import traceback

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from giu_cms_mcp.config import ConfigError, Secret, Settings
from giu_cms_mcp.store.db import create_engine, sqlalchemy_url
from giu_cms_mcp.store.migrate import alembic_config

PASSWORD = "fake-db-password"


def settings(database_url: str) -> Settings:
    return Settings(database_url=Secret(database_url))


@pytest.mark.parametrize(
    "scheme", ["postgresql", "postgres", "postgresql+psycopg"], ids=str
)
def test_url_uses_psycopg3(scheme: str) -> None:
    url = sqlalchemy_url(settings(f"{scheme}://giu:{PASSWORD}@db.local:5433/giu"))
    assert url.drivername == "postgresql+psycopg"
    assert (url.username, url.host, url.port, url.database) == (
        "giu",
        "db.local",
        5433,
        "giu",
    )
    assert url.password == PASSWORD


def test_engine_hides_password_and_parameters() -> None:
    engine = create_engine(settings(f"postgresql://giu:{PASSWORD}@localhost/giu"))
    try:
        assert engine.dialect.driver == "psycopg"
        assert engine.hide_parameters
        assert PASSWORD not in repr(engine)
        assert PASSWORD not in str(engine.url)
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "database_url",
    [f"mysql://giu:{PASSWORD}@localhost/giu", f"not a url {PASSWORD}"],
    ids=["other-database", "unparsable"],
)
def test_bad_url_is_a_config_error_without_the_value(database_url: str) -> None:
    with pytest.raises(ConfigError) as excinfo:
        sqlalchemy_url(settings(database_url))
    assert "DATABASE_URL" in str(excinfo.value)
    assert PASSWORD not in "".join(traceback.format_exception(excinfo.value))


def test_migrations_have_one_head() -> None:
    # Two heads means two branches added revisions in parallel: rebase one onto the other.
    assert len(ScriptDirectory.from_config(alembic_config()).get_heads()) == 1


def test_offline_upgrade_prints_sql(capsys: pytest.CaptureFixture[str]) -> None:
    command.upgrade(alembic_config(), "head", sql=True)
    sql = capsys.readouterr().out
    assert "CREATE TABLE alembic_version" in sql
    assert "COMMIT;" in sql
