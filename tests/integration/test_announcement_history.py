"""`AnnouncementHistory` on Postgres (T045)."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, delete, func, insert, select, text

from giu_cms_mcp.store.announcements import (
    AnnouncementChange,
    AnnouncementHistory,
    SinceLastLooked,
    announcement_versions,
)
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
OLD = "| TA | Day |\n|---|---|\n| Dr. Ahmed | Sun 10 |"
NEW = "| TA | Day |\n|---|---|\n| Dr. Ahmed | Tue 12 |"


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


def add_user(engine: Engine) -> str:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
    return str(user_id)


def version_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(
            select(func.count()).select_from(announcement_versions)
        ).scalar_one()


def test_a_baseline_then_only_changes_are_stored(engine: Engine) -> None:
    clock = FakeClock(T0)
    history = AnnouncementHistory(engine, clock=clock)
    user = add_user(engine)

    assert history.take_changes(user, 2617, 70) is None
    assert history.record(user, 2617, 70, OLD)
    assert not history.record(user, 2617, 70, OLD)
    clock.now = T0 + timedelta(hours=2)
    assert history.record(user, 2617, 70, NEW)

    with engine.connect() as connection:
        rows = connection.execute(
            select(
                announcement_versions.c.markdown,
                announcement_versions.c.seen_at,
                announcement_versions.c.diff_from_previous,
            ).order_by(announcement_versions.c.id)
        ).all()
    assert [tuple(row) for row in rows] == [
        (OLD, T0, None),
        (NEW, T0 + timedelta(hours=2), "- Dr. Ahmed row: Sun 10 → Tue 12"),
    ]


def test_changes_are_shown_once_and_every_version_is_kept(engine: Engine) -> None:
    clock = FakeClock(T0)
    history = AnnouncementHistory(engine, clock=clock)
    user = add_user(engine)
    history.record(user, 2617, 70, OLD)

    assert history.take_changes(user, 2617, 70) == SinceLastLooked([], True)
    assert history.take_changes(user, 2617, 70) == SinceLastLooked([], False)

    clock.now = T0 + timedelta(hours=1)
    history.record(user, 2617, 70, NEW)
    clock.now = T0 + timedelta(hours=2)
    history.record(user, 2617, 70, OLD)

    assert history.take_changes(user, 2617, 70) == SinceLastLooked(
        [
            AnnouncementChange(
                T0 + timedelta(hours=1), "- Dr. Ahmed row: Sun 10 → Tue 12"
            ),
            AnnouncementChange(
                T0 + timedelta(hours=2), "- Dr. Ahmed row: Tue 12 → Sun 10"
            ),
        ],
        False,
    )
    assert history.take_changes(user, 2617, 70) == SinceLastLooked([], False)
    assert version_count(engine) == 3


def test_users_courses_and_seasons_have_separate_histories(engine: Engine) -> None:
    history = AnnouncementHistory(engine)
    a, b = add_user(engine), add_user(engine)

    history.record(a, 2617, 70, OLD)
    history.record(a, 2617, 70, NEW)

    assert history.record(b, 2617, 70, NEW)
    assert history.record(a, 2618, 70, NEW)
    assert history.record(a, 2617, 65, NEW)
    changes = history.take_changes(b, 2617, 70)
    assert changes == SinceLastLooked([], True)
    a_changes = history.take_changes(a, 2617, 70)
    assert a_changes is not None and len(a_changes.changes) == 1


def test_deleting_the_user_deletes_their_history(engine: Engine) -> None:
    history = AnnouncementHistory(engine)
    a, b = add_user(engine), add_user(engine)
    history.record(a, 2617, 70, OLD)
    history.record(b, 2617, 70, OLD)

    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == UUID(a)))

    assert version_count(engine) == 1


def test_dev_mode_adds_the_local_user_on_first_write(engine: Engine) -> None:
    local = uuid4()
    history = AnnouncementHistory(engine, local_user=local)

    assert history.record("anything", 2617, 70, OLD)
    assert not history.record("dev", 2617, 70, OLD)

    with engine.connect() as connection:
        owner = connection.execute(select(announcement_versions.c.user_id)).scalar_one()
    assert owner == local
