"""The worker's scheduled 90-day retention sweep (T058) against the Postgres named by
DATABASE_URL, with a fake clock."""

import secrets
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import Job, jobs
from giu_cms_mcp.store.notifications import (
    LINK_CODE_LIFETIME,
    SENT_LOG_RETENTION,
    NotifierCopy,
    NotifyState,
    add_link_code,
    load_copy,
    record_sent,
    save_copy,
    set_notify_state,
    was_sent,
)
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.vault import (
    UNUSED_CONNECTION_LIFETIME,
    connections,
    users,
    vault_entries,
)
from giu_cms_mcp.worker import loop
from giu_cms_mcp.worker.loop import RETENTION_SWEEP_INTERVAL, RetentionSweep, run

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)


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


def add_connection(engine: Engine, last_used_at: datetime) -> UUID:
    """A student with one active connection and its vault entry, last used then."""
    user_id, connection_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=last_used_at,
                last_seen_at=last_used_at,
            )
        )
        connection.execute(
            insert(connections).values(
                id=connection_id,
                user_id=user_id,
                client_id="fake-client",
                created_at=last_used_at,
                last_used_at=last_used_at,
                status="active",
            )
        )
        connection.execute(
            insert(vault_entries).values(
                connection_id=connection_id,
                ciphertext=b"fake-ciphertext",
                nonce=b"0" * 12,
                version=1,
                created_at=last_used_at,
            )
        )
    return user_id


def remaining_users(engine: Engine) -> set[UUID]:
    with engine.connect() as connection:
        return set(connection.execute(select(users.c.id)).scalars())


def vault_entry_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return len(connection.execute(select(vault_entries.c.connection_id)).all())


def queue_job(engine: Engine) -> None:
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


def run_until_one_job_is_done(engine: Engine, clock: FakeClock) -> None:
    """Run the worker loop as `main` does, stopping after its first job."""
    queue_job(engine)
    stop = threading.Event()

    def handle(job: Job) -> None:
        stop.set()

    run(engine, "worker-a", stop, {"extract": handle}, poll_interval=0.01, clock=clock)
    assert stop.is_set()


def test_worker_deletes_connections_unused_for_90_days_and_keeps_recent_ones(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    unused = add_connection(
        engine, T0 - UNUSED_CONNECTION_LIFETIME - timedelta(hours=1)
    )
    recent = add_connection(engine, T0 - timedelta(days=1))
    caplog.set_level("INFO", logger=loop.__name__)

    run_until_one_job_is_done(engine, FakeClock(T0))

    assert remaining_users(engine) == {recent}
    assert vault_entry_count(engine) == 1
    assert "Retention sweep deleted 1 expired connection(s)" in caplog.text
    assert str(unused) not in caplog.text
    assert str(recent) not in caplog.text


def test_worker_deletes_old_sent_log_rows_and_abandoned_link_codes(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    abandoned = add_connection(engine, T0)
    with engine.begin() as connection:
        set_notify_state(connection, abandoned, NotifyState.PENDING)
        save_copy(
            connection,
            abandoned,
            NotifierCopy(uuid4(), b"c" * 48, b"n" * 12, b"w" * 256, "v1", T0),
        )
        add_link_code(
            connection, abandoned, secrets.token_bytes(32), T0 - LINK_CODE_LIFETIME
        )
        record_sent(
            connection,
            abandoned,
            b"o" * 32,
            T0 - SENT_LOG_RETENTION - timedelta(hours=1),
        )
        record_sent(connection, abandoned, b"n" * 32, T0)
    caplog.set_level("INFO", logger=loop.__name__)

    run_until_one_job_is_done(engine, FakeClock(T0))

    with engine.connect() as connection:
        assert load_copy(connection, abandoned) is None
        assert was_sent(connection, abandoned, b"n" * 32)
        assert not was_sent(connection, abandoned, b"o" * 32)
    assert (
        "1 expired link code(s) with 1 pending notifications copy(ies),"
        " and 1 old sent-log row(s)"
    ) in caplog.text
    assert str(abandoned) not in caplog.text


def test_sweep_runs_once_per_interval_on_the_clock(engine: Engine) -> None:
    clock = FakeClock(T0)
    sweep = RetentionSweep(engine, clock)
    # Reaches 90 days unused half an interval after the first sweep.
    add_connection(
        engine, T0 - UNUSED_CONNECTION_LIFETIME + RETENTION_SWEEP_INTERVAL / 2
    )
    recent = add_connection(engine, T0)

    assert sweep.run_if_due() == 0
    clock.now = T0 + RETENTION_SWEEP_INTERVAL * 3 / 4
    assert sweep.run_if_due() is None
    assert len(remaining_users(engine)) == 2

    clock.now = T0 + RETENTION_SWEEP_INTERVAL
    assert sweep.run_if_due() == 1
    assert remaining_users(engine) == {recent}


def test_workers_sweeping_at_the_same_time_delete_each_connection_once(
    engine: Engine,
) -> None:
    for _ in range(3):
        add_connection(engine, T0 - UNUSED_CONNECTION_LIFETIME - timedelta(days=1))
    recent = add_connection(engine, T0)
    sweeps = [RetentionSweep(engine, FakeClock(T0)) for _ in range(2)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(RetentionSweep.run_if_due, sweeps))

    assert sorted(count or 0 for count in counts) in ([0, 3], [1, 2])
    assert sum(count or 0 for count in counts) == 3
    assert remaining_users(engine) == {recent}


def test_a_failed_sweep_does_not_stop_the_worker(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail(engine: Engine, now: datetime | None = None) -> int:
        raise RuntimeError("fake failure naming a student")

    monkeypatch.setattr(loop, "delete_expired_connections", fail)

    run_until_one_job_is_done(engine, FakeClock(T0))

    assert "Retention sweep failed: Unexpected error (RuntimeError)" in caplog.text
    assert "student" not in caplog.text
