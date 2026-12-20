"""The `settings` table: one row per server-wide setting (data-model.md#settings).

The settings are `cms_paused`, the kill switch, and `portal_paused`, the portal's
own switch (docs/engineering/operations.md#kill-switch).
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, Engine, MetaData, Table, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert

metadata = MetaData()

# Mirrors migration 0007; Core only, no ORM.
settings = Table(
    "settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

CMS_PAUSED = "cms_paused"
PORTAL_PAUSED = "portal_paused"


def read_flag(engine: Engine, key: str) -> bool:
    """True if the setting `key` is `true`. A missing row counts as off."""
    with engine.connect() as connection:
        value = connection.execute(
            select(settings.c.value).where(settings.c.key == key)
        ).scalar_one_or_none()
    return value is True


def flag_changed_at(engine: Engine, key: str) -> datetime | None:
    """When the setting `key` was last written, or `None` if it never was."""
    with engine.connect() as connection:
        return connection.execute(
            select(settings.c.updated_at).where(settings.c.key == key)
        ).scalar_one_or_none()


def write_flag(engine: Engine, key: str, value: bool) -> None:
    """Set the setting `key` to `value`."""
    statement = insert(settings).values(key=key, value=value, updated_at=func.now())
    statement = statement.on_conflict_do_update(
        index_elements=[settings.c.key],
        set_={"value": statement.excluded.value, "updated_at": func.now()},
    )
    with engine.begin() as connection:
        connection.execute(statement)


def read_cms_paused(engine: Engine) -> bool:
    """True if the kill switch is on in the database. A missing row counts as off."""
    return read_flag(engine, CMS_PAUSED)


def cms_paused_changed_at(engine: Engine) -> datetime | None:
    """When the kill switch was last written, or `None` if it never was."""
    return flag_changed_at(engine, CMS_PAUSED)


def write_cms_paused(engine: Engine, paused: bool) -> None:
    """Turn the kill switch on or off in the database."""
    write_flag(engine, CMS_PAUSED, paused)


def read_portal_paused(engine: Engine) -> bool:
    """True if the portal's own switch is on in the database (T088 Q3)."""
    return read_flag(engine, PORTAL_PAUSED)
