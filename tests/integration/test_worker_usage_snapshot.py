"""The worker's usage totals for the owner's dashboard (T142) against the Postgres
named by DATABASE_URL, with a fake clock."""

import json
import logging
import secrets
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, text

from giu_cms_mcp.logs import JsonFormatter
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import Job, jobs
from giu_cms_mcp.store.notifications import NotifyState, link_chat, set_notify_state
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.usage import UsageCounts, count_usage
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME, connections, users
from giu_cms_mcp.worker import loop
from giu_cms_mcp.worker.loop import USAGE_SNAPSHOT_INTERVAL, UsageSnapshot, run

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE users, oauth_clients, jobs, file_pages, files CASCADE")
        )
        connection.execute(
            insert(oauth_clients).values(
                client_id="fake-client", metadata={}, created_at=T0
            )
        )
    yield migrated_engine


def add_student(engine: Engine, *used: tuple[str, timedelta]) -> UUID:
    """A student with one connection per (status, how long ago it was last used)."""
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
        for status, ago in used:
            connection.execute(
                insert(connections).values(
                    id=uuid4(),
                    user_id=user_id,
                    client_id="fake-client",
                    created_at=T0 - ago,
                    last_used_at=T0 - ago,
                    status=status,
                )
            )
    return user_id


def add_notifications(
    engine: Engine, state: NotifyState, chat_id: int | None = None
) -> UUID:
    user_id = add_student(engine)
    with engine.begin() as connection:
        set_notify_state(connection, user_id, state)
        if chat_id is not None:
            link_chat(connection, user_id, chat_id, T0, display_name="Fake Student")
    return user_id


def test_no_students_counts_as_zeros(engine: Engine) -> None:
    assert count_usage(engine, T0) == UsageCounts(0, 0, 0, 0, 0, 0, 0, 0)


def test_students_are_counted_once_and_by_their_latest_use(engine: Engine) -> None:
    add_student(engine, ("active", HOUR), ("active", 3 * DAY), ("invalid", HOUR))
    add_student(engine, ("active", DAY - timedelta(minutes=1)))
    add_student(engine, ("active", DAY + timedelta(minutes=1)))
    add_student(engine, ("active", 7 * DAY + timedelta(minutes=1)))

    counts = count_usage(engine, T0)

    assert counts.students_connected == 4
    assert counts.connections_active == 5
    assert counts.students_active_24h == 2
    assert counts.students_active_7d == 3
    assert counts.students_sign_in_needed == 0


def test_disconnected_refused_and_expired_connections_are_not_connected(
    engine: Engine,
) -> None:
    add_student(engine, ("revoked", HOUR))
    add_student(engine, ("invalid", HOUR), ("invalid", 2 * HOUR))
    add_student(engine, ("active", UNUSED_CONNECTION_LIFETIME))
    add_student(engine)

    assert count_usage(engine, T0) == UsageCounts(
        students_connected=0,
        students_active_24h=0,
        students_active_7d=0,
        students_sign_in_needed=1,
        connections_active=0,
        telegram_linked=0,
        notifications_on=0,
        notifications_stopped=0,
    )


def test_notifications_are_counted_by_link_and_state(engine: Engine) -> None:
    add_notifications(engine, NotifyState.ON, chat_id=700001)
    add_notifications(engine, NotifyState.ON, chat_id=700002)
    add_notifications(engine, NotifyState.OFF, chat_id=700003)
    add_notifications(engine, NotifyState.AUTH_STOPPED, chat_id=700004)
    add_notifications(engine, NotifyState.PENDING)

    counts = count_usage(engine, T0)

    assert counts.telegram_linked == 4
    assert counts.notifications_on == 2
    assert counts.notifications_stopped == 1


def test_snapshot_line_has_totals_only(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    add_student(engine, ("active", HOUR))
    add_notifications(engine, NotifyState.ON, chat_id=700001)
    caplog.set_level(logging.INFO, logger=loop.__name__)

    UsageSnapshot(engine, FakeClock(T0)).run_if_due()

    (record,) = caplog.records
    line = json.loads(JsonFormatter("worker").format(record))
    for name in ("ts", "level", "process", "logger"):
        del line[name]
    assert line == {
        "event": "usage_snapshot",
        "students_connected": 1,
        "students_active_24h": 1,
        "students_active_7d": 1,
        "students_sign_in_needed": 0,
        "connections_active": 1,
        "telegram_linked": 1,
        "notifications_on": 1,
        "notifications_stopped": 0,
    }


def test_snapshot_runs_once_per_interval_on_the_clock(engine: Engine) -> None:
    clock = FakeClock(T0)
    snapshot = UsageSnapshot(engine, clock)

    assert snapshot.run_if_due() is not None
    clock.now = T0 + USAGE_SNAPSHOT_INTERVAL * 3 / 4
    assert snapshot.run_if_due() is None
    clock.now = T0 + USAGE_SNAPSHOT_INTERVAL
    assert snapshot.run_if_due() is not None


def test_a_failed_snapshot_does_not_stop_the_worker(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail(engine: Engine, now: datetime) -> UsageCounts:
        raise RuntimeError("fake failure naming a student")

    monkeypatch.setattr(loop, "count_usage", fail)
    with engine.begin() as connection:
        file_id = connection.execute(
            insert(files)
            .values(
                url="/Uploads/2617/70/1/fake.pdf",
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(jobs).values(kind="extract", file_id=file_id, payload={})
        )
    stop = threading.Event()

    def handle(job: Job) -> None:
        stop.set()

    run(
        engine,
        "worker-a",
        stop,
        {"extract": handle},
        poll_interval=0.01,
        clock=FakeClock(T0),
    )

    assert stop.is_set()
    (failure,) = [r for r in caplog.records if r.message == "usage_snapshot_failed"]
    line = JsonFormatter("worker").format(failure)
    assert json.loads(line)["error"] == "RuntimeError"
    assert "student" not in line
