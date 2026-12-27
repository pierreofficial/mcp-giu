"""The `settings` table: one row per server-wide setting (data-model.md#settings).

The settings are `cms_paused`, the kill switch, `portal_paused`, the portal's own
switch (docs/engineering/operations.md#kill-switch), `notifications_paused`, the
notifier's switch, `lecture_images_paused`, which stops attaching and drawing lecture
images (T145), `study_skills_paused`, which stops giving the study skills (T148),
`course_loading_paused`, which stops loading courses after a reply (T163), and
`notify_fast`, when each notifier category last found a new item
(T117, D18 decision 4.1).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Column,
    Connection,
    DateTime,
    Engine,
    MetaData,
    Table,
    Text,
    func,
    select,
)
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
NOTIFICATIONS_PAUSED = "notifications_paused"
"""The notifier's switch (D18 decision 5). `NOTIFICATIONS_PAUSED` in the notifier's
environment forces it on."""
LECTURE_IMAGES_PAUSED = "lecture_images_paused"
"""`read_file` attaches no images and the worker draws none in advance (T145)."""
STUDY_SKILLS_PAUSED = "study_skills_paused"
"""`outline` ignores `task` and the prompts have no skill text (T148)."""
COURSE_LOADING_PAUSED = "course_loading_paused"
"""No course file is downloaded after a reply, and search waits for none (T163)."""
NOTIFY_FAST = "notify_fast"
"""`{category: ISO time}`: when the notifier last found a new item in a category
with a faster cadence (exam seats, transcript)."""


def read_flag(engine: Engine, key: str) -> bool:
    """True if the setting `key` is `true`. A missing row counts as off."""
    with engine.connect() as connection:
        value = connection.execute(
            select(settings.c.value).where(settings.c.key == key)
        ).scalar_one_or_none()
    return value is True


def read_value(engine: Engine, key: str) -> Any:
    """The JSON value of the setting `key`, or `None` if there is no row."""
    with engine.connect() as connection:
        return connection.execute(
            select(settings.c.value).where(settings.c.key == key)
        ).scalar_one_or_none()


def write_value(engine: Engine, key: str, value: Any) -> None:
    """Set the setting `key` to the JSON `value`."""
    statement = insert(settings).values(key=key, value=value, updated_at=func.now())
    statement = statement.on_conflict_do_update(
        index_elements=[settings.c.key],
        set_={"value": statement.excluded.value, "updated_at": func.now()},
    )
    with engine.begin() as connection:
        connection.execute(statement)


def mark_notify_fast(connection: Connection, category: str, at: datetime) -> None:
    """Record in `notify_fast` that `category` found a new item at `at`.

    Merged into the stored object in SQL, so two notifiers marking different
    categories at once both keep theirs.
    """
    value = {category: at.isoformat()}
    statement = insert(settings).values(
        key=NOTIFY_FAST, value=value, updated_at=func.now()
    )
    statement = statement.on_conflict_do_update(
        index_elements=[settings.c.key],
        set_={
            "value": settings.c.value.op("||")(statement.excluded.value),
            "updated_at": func.now(),
        },
    )
    connection.execute(statement)


def read_notify_fast(connection: Connection) -> dict[str, datetime]:
    """`notify_fast`: when each category last found a new item. Bad entries are
    ignored (they only cost the faster cadence)."""
    value = connection.execute(
        select(settings.c.value).where(settings.c.key == NOTIFY_FAST)
    ).scalar_one_or_none()
    found: dict[str, datetime] = {}
    if not isinstance(value, dict):
        return found
    for category, text in value.items():
        try:
            at = datetime.fromisoformat(str(text))
        except ValueError:
            continue
        if at.tzinfo is not None:
            found[str(category)] = at
    return found


def flag_changed_at(engine: Engine, key: str) -> datetime | None:
    """When the setting `key` was last written, or `None` if it never was."""
    with engine.connect() as connection:
        return connection.execute(
            select(settings.c.updated_at).where(settings.c.key == key)
        ).scalar_one_or_none()


def write_flag(engine: Engine, key: str, value: bool) -> None:
    """Set the setting `key` to `value`."""
    write_value(engine, key, value)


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
