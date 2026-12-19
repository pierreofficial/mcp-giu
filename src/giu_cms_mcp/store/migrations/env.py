"""Alembic environment: runs the revisions in versions/ against `DATABASE_URL`.

Run with `uv run alembic upgrade head`, or from code with
`giu_cms_mcp.store.migrate.upgrade_to_head`, which passes its own connection.
"""

from alembic import context
from sqlalchemy import Connection

from giu_cms_mcp.store.db import create_engine

config = context.config


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        run_migrations(connection)
        return
    engine = create_engine()
    try:
        with engine.connect() as connection:
            run_migrations(connection)
    finally:
        engine.dispose()


def run_offline() -> None:
    # `alembic upgrade head --sql` prints the SQL without connecting.
    context.configure(dialect_name="postgresql", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
