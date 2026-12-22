"""Crash reclaim of worker jobs (T110) against the Postgres named by DATABASE_URL."""

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import Engine, insert, inspect, select, text, update

from giu_cms_mcp.config import JobLease
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import (
    Job,
    JobKind,
    Reclaim,
    abandoned_error,
    claim_job,
    finish_job,
    jobs,
    queue_job,
    reclaim_stale_jobs,
    renew_job_lease,
)
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head
from giu_cms_mcp.worker import loop
from giu_cms_mcp.worker.loop import RECLAIM_INTERVAL, StaleJobReclaim, run, run_one

LEASE = 180
MAX_ATTEMPTS = 3
T0 = datetime(2026, 12, 22, 12, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


def add_file(engine: Engine, status: str = "processing") -> int:
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"/Uploads/2617/70/1/fake-{time.monotonic_ns()}.pdf",
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
                status=status,
            )
            .returning(files.c.id)
        ).scalar_one()
    return file_id


def queue(engine: Engine, kind: JobKind, file_id: int) -> int:
    with engine.begin() as connection:
        return queue_job(connection, kind=kind, file_id=file_id, payload={})


def crash(engine: Engine, job_id: int, *, attempts: int | None = None) -> None:
    """The worker holding `job_id` died: its lease stopped long ago."""
    values: dict[str, object] = {
        "heartbeat_at": text("now() - interval '1 hour'"),
        "locked_at": text("now() - interval '1 hour'"),
    }
    if attempts is not None:
        values["attempts"] = attempts
    with engine.begin() as connection:
        connection.execute(update(jobs).where(jobs.c.id == job_id).values(**values))


def claimed(engine: Engine, worker: str) -> Job:
    job = claim_job(engine, worker)
    assert job is not None
    return job


def job_row(engine: Engine, job_id: int) -> dict[str, object]:
    with engine.connect() as connection:
        row = connection.execute(select(jobs).where(jobs.c.id == job_id)).one()
    return dict(row._mapping)


def file_row(engine: Engine, file_id: int) -> tuple[str, str | None]:
    with engine.connect() as connection:
        row = connection.execute(
            select(files.c.status, files.c.error).where(files.c.id == file_id)
        ).one()
    return row.status, row.error


def reclaim(engine: Engine) -> Reclaim:
    return reclaim_stale_jobs(engine, LEASE, MAX_ATTEMPTS)


def test_claim_starts_the_lease(engine: Engine) -> None:
    job_id = queue(engine, "extract", add_file(engine))
    claimed(engine, "worker-a")
    row = job_row(engine, job_id)
    assert row["heartbeat_at"] is not None
    assert row["heartbeat_at"] == row["locked_at"]


def test_a_crashed_job_is_queued_again_and_completes(engine: Engine) -> None:
    job_id = queue(engine, "extract", add_file(engine))
    claimed(engine, "worker-a")
    crash(engine, job_id)

    result = reclaim(engine)

    assert [(job.id, job.kind) for job in result.requeued] == [(job_id, "extract")]
    assert result.failed == []
    row = job_row(engine, job_id)
    assert (row["status"], row["attempts"], row["error"]) == ("queued", 1, None)
    assert (row["locked_at"], row["locked_by"], row["heartbeat_at"]) == (None,) * 3
    seen: list[int] = []
    assert run_one(engine, "worker-b", {"extract": lambda job: seen.append(job.id)})
    assert seen == [job_id]
    row = job_row(engine, job_id)
    assert (row["status"], row["attempts"], row["locked_by"]) == ("done", 2, "worker-b")


def test_a_reclaimed_job_keeps_its_priority(engine: Engine) -> None:
    file_id = add_file(engine)
    ocr = queue(engine, "ocr", file_id)
    claimed(engine, "worker-a")
    crash(engine, ocr)
    extract = queue(engine, "extract", file_id)
    reclaim(engine)
    assert claimed(engine, "worker-b").id == extract
    assert claimed(engine, "worker-b").id == ocr


@pytest.mark.parametrize("kind", ["extract", "ocr"])
def test_a_job_past_its_last_attempt_fails_with_its_file(
    engine: Engine, kind: JobKind
) -> None:
    file_id = add_file(engine)
    job_id = queue(engine, kind, file_id)
    claimed(engine, "worker-a")
    crash(engine, job_id, attempts=MAX_ATTEMPTS)
    # A later OCR batch of the same file, still queued.
    batch = queue(engine, "ocr", file_id)
    other_file = add_file(engine)
    other_batch = queue(engine, "ocr", other_file)

    result = reclaim(engine)

    error = (
        "The worker stopped 3 times while reading this file, so it was not tried again."
    )
    assert abandoned_error(MAX_ATTEMPTS) == error
    assert result.requeued == []
    assert [(job.id, job.kind) for job in result.failed] == [(job_id, kind)]
    row = job_row(engine, job_id)
    assert (row["status"], row["error"], row["attempts"]) == ("failed", error, 3)
    assert file_row(engine, file_id) == ("failed", error)
    assert (job_row(engine, batch)["status"], job_row(engine, batch)["error"]) == (
        "failed",
        error,
    )
    assert file_row(engine, other_file) == ("processing", None)
    assert job_row(engine, other_batch)["status"] == "queued"


def test_an_abandoned_render_fails_the_job_only(engine: Engine) -> None:
    file_id = add_file(engine, status="ready")
    job_id = queue(engine, "render", file_id)
    claimed(engine, "worker-a")
    crash(engine, job_id, attempts=MAX_ATTEMPTS)

    reclaim(engine)

    assert job_row(engine, job_id)["status"] == "failed"
    assert file_row(engine, file_id) == ("ready", None)


def test_an_abandoned_job_does_not_fail_a_file_read_since(engine: Engine) -> None:
    file_id = add_file(engine, status="ready")
    job_id = queue(engine, "ocr", file_id)
    claimed(engine, "worker-a")
    crash(engine, job_id, attempts=MAX_ATTEMPTS)

    reclaim(engine)

    assert job_row(engine, job_id)["status"] == "failed"
    assert file_row(engine, file_id) == ("ready", None)


def test_a_job_with_a_fresh_lease_is_not_reclaimed(engine: Engine) -> None:
    job_id = queue(engine, "ocr", add_file(engine))
    job = claimed(engine, "worker-a")
    # Claimed an hour ago, but its worker renewed the lease just now.
    crash(engine, job_id)
    assert renew_job_lease(engine, job, "worker-a")

    assert reclaim(engine) == Reclaim(requeued=[], failed=[])
    assert job_row(engine, job_id)["status"] == "running"


def test_a_job_claimed_before_the_lease_existed_uses_its_claim_time(
    engine: Engine,
) -> None:
    file_id = add_file(engine)
    old, recent = queue(engine, "extract", file_id), queue(engine, "extract", file_id)
    claimed(engine, "worker-a")
    claimed(engine, "worker-a")
    crash(engine, old)
    with engine.begin() as connection:
        connection.execute(update(jobs).values(heartbeat_at=None))

    assert [job.id for job in reclaim(engine).requeued] == [old]
    assert job_row(engine, recent)["status"] == "running"


def test_a_running_handler_keeps_its_lease_past_the_lease_time(engine: Engine) -> None:
    job_id = queue(engine, "ocr", add_file(engine))
    lease = JobLease(lease_seconds=1, max_attempts=MAX_ATTEMPTS)
    reclaims: list[Reclaim] = []

    def long_job(job: Job) -> None:
        for _ in range(5):
            time.sleep(0.5)
            reclaims.append(reclaim_stale_jobs(engine, lease.lease_seconds, 3))

    assert run_one(engine, "worker-a", {"ocr": long_job}, lease)
    assert reclaims == [Reclaim(requeued=[], failed=[])] * 5
    row = job_row(engine, job_id)
    assert (row["status"], row["attempts"]) == ("done", 1)


def test_a_lost_lease_stops_renewing_and_the_result_is_dropped(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    job_id = queue(engine, "ocr", add_file(engine))
    lease = JobLease(lease_seconds=1, max_attempts=MAX_ATTEMPTS)

    def reclaimed_while_running(job: Job) -> None:
        # The renewal thread may renew the lease, or hold the row lock, between the
        # crash and the reclaim; try until the reclaim wins.
        for _ in range(50):
            crash(engine, job.id)
            if reclaim_stale_jobs(engine, 1, 3).requeued:
                break
        else:
            pytest.fail("the job was never reclaimed")
        time.sleep(0.5)

    with caplog.at_level(logging.WARNING, logger=loop.__name__):
        assert run_one(engine, "worker-a", {"ocr": reclaimed_while_running}, lease)

    lost = [r for r in caplog.records if r.getMessage() == "job_lease_lost"]
    assert len(lost) == 1
    assert (getattr(lost[0], "job_id", None), getattr(lost[0], "kind", None)) == (
        job_id,
        "ocr",
    )
    row = job_row(engine, job_id)
    assert (row["status"], row["locked_by"], row["heartbeat_at"]) == (
        "queued",
        None,
        None,
    )


def test_the_old_claim_cannot_renew_or_finish_a_reclaimed_job(engine: Engine) -> None:
    job_id = queue(engine, "extract", add_file(engine))
    old = claimed(engine, "host:1")
    crash(engine, job_id)
    reclaim(engine)
    # The container restarted with the same hostname and pid and claimed it again.
    new = claimed(engine, "host:1")
    assert (new.id, new.attempts) == (job_id, 2)

    assert not renew_job_lease(engine, old, "host:1")
    finish_job(engine, old, "host:1", "failed", "Unexpected error (ValueError)")
    row = job_row(engine, job_id)
    assert (row["status"], row["error"]) == ("running", None)

    assert renew_job_lease(engine, new, "host:1")
    finish_job(engine, new, "host:1", "done")
    assert job_row(engine, job_id)["status"] == "done"


def test_reclaim_skips_a_job_whose_row_is_locked(engine: Engine) -> None:
    job_id = queue(engine, "extract", add_file(engine))
    claimed(engine, "worker-a")
    crash(engine, job_id)
    with ThreadPoolExecutor(max_workers=1) as pool, engine.begin() as locker:
        # The worker's lease renewal holds the row lock.
        locker.execute(select(jobs.c.id).where(jobs.c.id == job_id).with_for_update())
        result = pool.submit(reclaim, engine).result(timeout=10)
    assert result == Reclaim(requeued=[], failed=[])
    assert job_row(engine, job_id)["status"] == "running"


def test_concurrent_reclaims_and_claims_never_take_a_job_twice(engine: Engine) -> None:
    file_id = add_file(engine)
    job_ids = [queue(engine, "extract", file_id) for _ in range(40)]
    while claim_job(engine, "crashed-worker") is not None:
        pass
    for job_id in job_ids:
        crash(engine, job_id)
    workers = 4
    start = threading.Barrier(workers)

    def reclaim_then_claim(worker: str) -> tuple[list[int], list[int]]:
        start.wait()
        requeued = [job.id for job in reclaim(engine).requeued]
        taken = []
        while (job := claim_job(engine, worker)) is not None:
            taken.append(job.id)
        return requeued, taken

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(
            pool.map(reclaim_then_claim, [f"worker-{n}" for n in range(workers)])
        )

    requeued = [job_id for result in results for job_id in result[0]]
    taken = [job_id for result in results for job_id in result[1]]
    assert sorted(requeued) == job_ids
    assert sorted(taken) == job_ids
    with engine.connect() as connection:
        assert connection.execute(
            select(jobs.c.status, jobs.c.attempts).distinct()
        ).all() == [("running", 2)]


def test_reclaim_runs_at_once_then_every_interval(engine: Engine) -> None:
    file_id = add_file(engine)
    first = queue(engine, "extract", file_id)
    claimed(engine, "worker-a")
    crash(engine, first)
    clock = FakeClock(T0)
    stale = StaleJobReclaim(engine, JobLease(), clock)

    startup = stale.run_if_due()
    assert startup is not None and [job.id for job in startup.requeued] == [first]

    second = queue(engine, "render", file_id)
    claimed(engine, "worker-a")
    claimed(engine, "worker-a")
    crash(engine, second)
    clock.now = T0 + RECLAIM_INTERVAL - timedelta(seconds=1)
    assert stale.run_if_due() is None
    assert job_row(engine, second)["status"] == "running"
    clock.now = T0 + RECLAIM_INTERVAL
    later = stale.run_if_due()
    assert later is not None and [job.id for job in later.requeued] == [second]


def test_reclaim_logs_each_job_without_its_payload(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    file_id = add_file(engine)
    requeued, abandoned = (
        queue(engine, "extract", file_id),
        queue(engine, "ocr", file_id),
    )
    claimed(engine, "worker-a")
    claimed(engine, "worker-a")
    crash(engine, requeued)
    crash(engine, abandoned, attempts=MAX_ATTEMPTS)

    with caplog.at_level(logging.WARNING, logger=loop.__name__):
        StaleJobReclaim(engine, JobLease(), FakeClock(T0)).run_if_due()

    events = {
        (r.getMessage(), getattr(r, "job_id", None), getattr(r, "kind", None))
        for r in caplog.records
    }
    assert events == {
        ("job_reclaimed", requeued, "extract"),
        ("job_abandoned", abandoned, "ocr"),
    }
    assert "originals/fake.pdf" not in caplog.text


def test_a_failing_reclaim_is_logged_and_the_jobs_go_on(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*args: object) -> Reclaim:
        raise ConnectionError("fake-secret-in-a-message")

    monkeypatch.setattr(loop, "reclaim_stale_jobs", fail)
    job_id = queue(engine, "extract", add_file(engine))
    stop = threading.Event()

    with caplog.at_level(logging.WARNING, logger=loop.__name__):
        run(
            engine,
            "worker-a",
            stop,
            {"extract": lambda job: stop.set()},
            poll_interval=0.01,
            clock=FakeClock(T0),
        )

    assert job_row(engine, job_id)["status"] == "done"
    assert [r.getMessage() for r in caplog.records] == ["job_reclaim_failed"]
    assert "fake-secret-in-a-message" not in caplog.text


def test_the_worker_reclaims_a_crashed_job_at_startup(engine: Engine) -> None:
    job_id = queue(engine, "extract", add_file(engine))
    claimed(engine, "worker-before-restart")
    crash(engine, job_id)
    stop = threading.Event()
    seen: list[int] = []

    def handle(job: Job) -> None:
        seen.append(job.id)
        stop.set()

    run(engine, "worker-after-restart", stop, {"extract": handle}, poll_interval=0.01)

    assert seen == [job_id]
    row = job_row(engine, job_id)
    assert (row["status"], row["attempts"], row["locked_by"]) == (
        "done",
        2,
        "worker-after-restart",
    )


def test_migration_0018_adds_and_removes_the_lease(engine: Engine) -> None:
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0017")
            inspector = inspect(connection)
            columns_before = {c["name"] for c in inspector.get_columns("jobs")}
            indexes_before = {i["name"] for i in inspector.get_indexes("jobs")}
            command.upgrade(config, "0018")
            inspector = inspect(connection)
            columns_after = {c["name"] for c in inspector.get_columns("jobs")}
            indexes_after = {i["name"] for i in inspector.get_indexes("jobs")}
    finally:
        upgrade_to_head(engine)

    assert "heartbeat_at" not in columns_before
    assert "jobs_running_idx" not in indexes_before
    assert "heartbeat_at" in columns_after
    assert "jobs_running_idx" in indexes_after
