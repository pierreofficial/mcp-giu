"""The `settings` table: one row per server-wide setting (data-model.md#settings).

The only setting is `cms_paused`, the kill switch (docs/engineering/operations.md#kill-switch).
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


def read_cms_paused(engine: Engine) -> bool:
    """True if the kill switch is on in the database. A missing row counts as off."""
    with engine.connect() as connection:
        value = connection.execute(
            select(settings.c.value).where(settings.c.key == CMS_PAUSED)
        ).scalar_one_or_none()
    return value is True


def cms_paused_changed_at(engine: Engine) -> datetime | None:
    """When the kill switch was last written, or `None` if it never was."""
    with engine.connect() as connection:
        return connection.execute(
            select(settings.c.updated_at).where(settings.c.key == CMS_PAUSED)
        ).scalar_one_or_none()


def write_cms_paused(engine: Engine, paused: bool) -> None:
    """Turn the kill switch on or off in the database."""
    statement = insert(settings).values(
        key=CMS_PAUSED, value=paused, updated_at=func.now()
    )
    statement = statement.on_conflict_do_update(
        index_elements=[settings.c.key],
        set_={"value": statement.excluded.value, "updated_at": func.now()},
    )
    with engine.begin() as connection:
        connection.execute(statement)
