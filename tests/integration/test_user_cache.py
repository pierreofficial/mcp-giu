"""`UserCache` and the expired-entry sweep on Postgres (T041)."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, delete, func, insert, select, text

from giu_cms_mcp.store.cache import (
    DEV_USERNAME_KEY,
    CacheEntry,
    UserCache,
    cache_entries,
    delete_expired_entries,
)
from giu_cms_mcp.store.vault import users
from giu_cms_mcp.worker.loop import RetentionSweep

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
TTL = timedelta(minutes=30)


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


def entry_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(
            select(func.count()).select_from(cache_entries)
        ).scalar_one()


def test_an_entry_is_returned_with_its_age_until_it_expires(engine: Engine) -> None:
    clock = FakeClock(T0)
    cache = UserCache(engine, clock=clock)
    user = add_user(engine)
    payload = {"courses": [{"course_id": 2617, "name": "Fake Course"}]}

    assert cache.get(user, "courses:current") is None
    cache.put(user, "courses:current", payload, TTL)
    clock.now = T0 + TTL - timedelta(seconds=1)
    entry = cache.get(user, "courses:current")
    clock.now = T0 + TTL

    assert entry == CacheEntry(payload, TTL - timedelta(seconds=1))
    assert cache.get(user, "courses:current") is None


def test_users_never_see_each_others_entries(engine: Engine) -> None:
    cache = UserCache(engine, clock=FakeClock(T0))
    a, b = add_user(engine), add_user(engine)

    cache.put(a, "notifications", ["a's feed"], TTL)

    assert cache.get(b, "notifications") is None
    cache.put(b, "notifications", ["b's feed"], TTL)
    assert cache.get(a, "notifications") == CacheEntry(["a's feed"], timedelta(0))
    assert cache.get(b, "notifications") == CacheEntry(["b's feed"], timedelta(0))


def test_a_new_put_replaces_the_entry_and_restarts_its_ttl(engine: Engine) -> None:
    clock = FakeClock(T0)
    cache = UserCache(engine, clock=clock)
    user = add_user(engine)
    cache.put(user, "notification:50123", "old", TTL)
    clock.now = T0 + timedelta(minutes=20)

    cache.put(user, "notification:50123", "new", TTL)
    clock.now = T0 + timedelta(minutes=45)

    assert cache.get(user, "notification:50123") == CacheEntry(
        "new", timedelta(minutes=25)
    )
    assert entry_count(engine) == 1


def test_dev_mode_keeps_every_entry_under_its_own_user_row(engine: Engine) -> None:
    dev_user = uuid4()
    cache = UserCache(engine, clock=FakeClock(T0), local_user=dev_user)

    cache.put("dev", "courses:current", [], TTL)
    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == dev_user))
    cache.put("dev", "courses:all", [], TTL)

    with engine.connect() as connection:
        rows = connection.execute(select(users.c.id, users.c.username_key)).all()
    assert [(row.id, bytes(row.username_key)) for row in rows] == [
        (dev_user, DEV_USERNAME_KEY)
    ]
    assert cache.get("anyone", "courses:all") == CacheEntry([], timedelta(0))


def test_deleting_a_user_deletes_their_entries(engine: Engine) -> None:
    cache = UserCache(engine, clock=FakeClock(T0))
    a, b = add_user(engine), add_user(engine)
    cache.put(a, "courses:current", [], TTL)
    cache.put(b, "courses:current", [], TTL)

    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == UUID(a)))

    assert entry_count(engine) == 1
    assert cache.get(b, "courses:current") is not None


def test_the_retention_sweep_deletes_only_expired_entries(engine: Engine) -> None:
    clock = FakeClock(T0)
    cache = UserCache(engine, clock=clock)
    user = add_user(engine)
    cache.put(user, "chat:2617:70:newest:20", [], timedelta(minutes=5))
    cache.put(user, "courses:current", [], timedelta(hours=24))

    assert delete_expired_entries(engine, T0 + timedelta(minutes=4)) == 0
    assert (
        RetentionSweep(engine, FakeClock(T0 + timedelta(minutes=5))).run_if_due() == 0
    )

    assert entry_count(engine) == 1
    assert cache.get(user, "courses:current") is not None
