"""Connection-expiry warnings (T115, P13 R34) with a fake clock, against the
Postgres named by DATABASE_URL: 7 days and 1 day before, once each, and not after
the student uses GIU MCP again."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, text, update

from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.expiry import DueWarning, due_expiry_warnings
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.store.notifications import link_chat, record_sent
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME, connections, users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
EXPIRES = T0 + UNUSED_CONNECTION_LIFETIME
HASHER = NotifyHasher(Secret(b"k" * 32))


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
        connection.execute(
            insert(oauth_clients).values(
                client_id="fake-client", metadata={}, created_at=T0
            )
        )
    yield migrated_engine


def add_student(engine: Engine, *, linked: bool = True) -> tuple[UUID, UUID]:
    user_id, connection_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
        connection.execute(
            insert(connections).values(
                id=connection_id,
                user_id=user_id,
                client_id="fake-client",
                created_at=T0,
                last_used_at=T0,
                status="active",
            )
        )
        if linked:
            link_chat(connection, user_id, 4242, T0)
    return user_id, connection_id


def send(engine: Engine, now: datetime) -> list[DueWarning]:
    """What the scheduler (T117) does each run: send what is due, then record it."""
    due = due_expiry_warnings(engine, HASHER, now)
    with engine.begin() as connection:
        for warning in due:
            assert record_sent(connection, warning.user_id, warning.event_key, now)
    return due


def test_warnings_go_out_7_days_and_1_day_before_once_each(engine: Engine) -> None:
    user_id, _ = add_student(engine)
    add_student(engine, linked=False)

    assert send(engine, EXPIRES - timedelta(days=8)) == []
    [week] = send(engine, EXPIRES - timedelta(days=7))
    assert (week.user_id, week.chat_id) == (user_id, 4242)
    assert "about 7 days" in week.text
    assert send(engine, EXPIRES - timedelta(days=6)) == []
    [day] = send(engine, EXPIRES - timedelta(hours=23))
    assert "about 1 day" in day.text
    assert send(engine, EXPIRES - timedelta(hours=1)) == []
    assert send(engine, EXPIRES + timedelta(hours=1)) == []


def test_using_giu_mcp_again_cancels_the_warnings_until_the_new_expiry(
    engine: Engine,
) -> None:
    _, connection_id = add_student(engine)
    send(engine, EXPIRES - timedelta(days=7))
    used_again = EXPIRES - timedelta(days=3)
    with engine.begin() as connection:
        connection.execute(
            update(connections)
            .where(connections.c.id == connection_id)
            .values(last_used_at=used_again)
        )

    assert send(engine, EXPIRES - timedelta(hours=23)) == []
    new_expiry = used_again + UNUSED_CONNECTION_LIFETIME
    [week] = send(engine, new_expiry - timedelta(days=7))
    assert "about 7 days" in week.text
