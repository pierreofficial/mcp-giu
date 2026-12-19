"""Postgres access: SQLAlchemy Core on the psycopg 3 driver (D03, D05).

Queries use Core (tables and SQL expressions), never the ORM.
"""

from sqlalchemy import URL, Engine, make_url
from sqlalchemy import create_engine as sqlalchemy_create_engine
from sqlalchemy.exc import ArgumentError

from giu_cms_mcp.config import ConfigError, Settings, load_settings

DRIVERNAME = "postgresql+psycopg"
_POSTGRES_SCHEMES = frozenset({"postgresql", "postgres", DRIVERNAME})


def sqlalchemy_url(settings: Settings) -> URL:
    """`DATABASE_URL` as a SQLAlchemy URL for psycopg 3. Its repr hides the password."""
    try:
        url = make_url(settings.database_url.get_secret_value())
    except (ArgumentError, ValueError):
        # The parser's message may quote part of the URL, so it is not chained.
        raise ConfigError("DATABASE_URL is not a valid database URL.") from None
    if url.drivername not in _POSTGRES_SCHEMES:
        raise ConfigError("DATABASE_URL must be a postgresql:// URL.")
    return url.set(drivername=DRIVERNAME)


def create_engine(
    settings: Settings | None = None, *, connect_timeout: int | None = None
) -> Engine:
    """An engine for `DATABASE_URL` (default: settings from the environment).

    `hide_parameters` keeps bound values (tokens, ciphertext) out of SQL error
    messages and logs. `connect_timeout` (seconds) bounds each new connection
    attempt; without it the driver's default applies.
    """
    settings = load_settings() if settings is None else settings
    connect_args = (
        {} if connect_timeout is None else {"connect_timeout": connect_timeout}
    )
    return sqlalchemy_create_engine(
        sqlalchemy_url(settings),
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
