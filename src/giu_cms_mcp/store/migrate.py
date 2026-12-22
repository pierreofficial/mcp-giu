"""Alembic migrations in `store/migrations`, applied from code.

From the command line: `uv run alembic upgrade head` (configured in pyproject.toml),
or `mcp-giu migrate`, which the production migrate job runs: the upgrade, then the
app's DML-only role when `APP_DB_PASSWORD` is set (`store/app_role.py`, T066 F3).
"""

import logging
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

from giu_cms_mcp.store.app_role import (
    AppRoleError,
    app_role_from_environment,
    ensure_app_role,
)
from giu_cms_mcp.store.notifier_role import (
    ensure_notifier_role,
    notifier_role_from_environment,
)

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).with_name("migrations")


def alembic_config() -> Config:
    config = Config()
    # Config options use %-interpolation, so a literal % in the path is doubled.
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    return config


def upgrade_to_head(engine: Engine) -> None:
    """Apply every migration not yet applied. Does nothing if already at head."""
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def migrate(engine: Engine, environ: Mapping[str, str] | None = None) -> None:
    """Upgrade to head, then set up the app role if `APP_DB_PASSWORD` is set and the
    notifier role if `NOTIFIER_DB_PASSWORD` is set.

    The role steps read their settings before the upgrade, so a bad role name or
    password fails before anything changes.
    """
    app_role = app_role_from_environment(environ)
    notifier_role = notifier_role_from_environment(environ)
    upgrade_to_head(engine)
    if app_role is None:
        logger.info("app_role_skipped", extra={"reason": "no APP_DB_PASSWORD"})
    else:
        role, password = app_role
        with engine.begin() as connection:
            ensure_app_role(connection, role, password)
        logger.info("app_role_ready", extra={"role": role})
    if notifier_role is None:
        logger.info(
            "notifier_role_skipped", extra={"reason": "no NOTIFIER_DB_PASSWORD"}
        )
    else:
        role, password = notifier_role
        with engine.begin() as connection:
            ensure_notifier_role(connection, role, password)
        logger.info("notifier_role_ready", extra={"role": role})


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu migrate`: what the production migrate job runs. Needs
    `DATABASE_URL` (the admin login) and, for the app role, `APP_DB_PASSWORD`; for
    the notifier role, `NOTIFIER_DB_PASSWORD`."""
    from giu_cms_mcp.config import ConfigError, Secret, Settings
    from giu_cms_mcp.logs import configure_logging
    from giu_cms_mcp.store.db import create_engine

    env = dict(os.environ if environ is None else environ)
    try:
        if not env.get("DATABASE_URL"):
            raise ConfigError("Missing required environment variable: DATABASE_URL.")
        app_role_from_environment(env)
        notifier_role_from_environment(env)
        engine = create_engine(Settings(database_url=Secret(env["DATABASE_URL"])))
    except (ConfigError, AppRoleError) as error:
        print(f"mcp-giu migrate: {error}", file=sys.stderr)
        return 1
    configure_logging("migrate")
    try:
        migrate(engine, env)
    finally:
        engine.dispose()
    return 0
