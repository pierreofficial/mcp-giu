"""The jobs table and the worker loop against the Postgres named by DATABASE_URL."""

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from alembic import command
from sqlalchemy import Engine, func, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import (
    Job,
    JobKind,
    claim_job,
    finish_job,
    jobs,
    queue_job,
)
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head
from giu_cms_mcp.worker.errors import MAX_ERROR_LENGTH, JobError
from giu_cms_mcp.worker.loop import run, run_one

FAKE_SECRET = "fake-secret-from-a-file"
FILE_URL = "/Uploads/2617/70/1/fake.pdf"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
        # Every job points at a file (jobs_file_id_fkey).
        connection.execute(
            insert(files).values(
                url=FILE_URL,
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
        )
    yield migrated_engine


def queue_jobs(
    engine: Engine, *kinds: str, delay: timedelta | None = None
) -> list[int]:
    run_after = func.now() if delay is None else func.now() + delay
    with engine.begin() as connection:
        file_id = connection.execute(
            select(files.c.id).where(files.c.url == FILE_URL)
        ).scalar_one()
        return list(
            connection.execute(
                insert(jobs)
                .values(run_after=run_after)
                .returning(jobs.c.id, sort_by_parameter_order=True),
                [
                    {
                        "kind": kind,
                        "file_id": file_id,
                        "payload": {"path": "originals/fake.pdf"},
                    }
                    for kind in kinds
                ],
            ).scalars()
        )


def job_row(engine: Engine, job_id: int) -> dict[str, object]:
    with engine.connect() as connection:
        row = connection.execute(select(jobs).where(jobs.c.id == job_id)).one()
    return dict(row._mapping)


def test_claim_skips_a_job_locked_by_another_worker(engine: Engine) -> None:
    first, second = queue_jobs(engine, "extract", "extract")
    with ThreadPoolExecutor(max_workers=1) as pool, engine.begin() as locker:
        # Another worker's claim transaction holds the oldest job's row lock.
        locker.execute(select(jobs.c.id).where(jobs.c.id == first).with_for_update())
        claimed = pool.submit(claim_job, engine, "worker-b").result(timeout=10)
    assert claimed is not None
    assert claimed.id == second


def test_concurrent_workers_never_claim_the_same_job(engine: Engine) -> None:
    job_ids = queue_jobs(engine, *["extract"] * 40)
    workers = 4
    start = threading.Barrier(workers)

    def claim_all(worker: str) -> list[int]:
        start.wait()
        claimed = []
        while (job := claim_job(engine, worker)) is not None:
            claimed.append(job.id)
        return claimed

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(claim_all, [f"worker-{n}" for n in range(workers)]))

    claimed = [job_id for result in results for job_id in result]
    assert sorted(claimed) == job_ids
    with engine.connect() as connection:
        assert connection.execute(
            select(jobs.c.status, jobs.c.attempts).distinct()
        ).all() == [("running", 1)]


def test_successful_handler_marks_the_job_done(engine: Engine) -> None:
    (job_id,) = queue_jobs(engine, "extract")
    seen: list[Job] = []

    assert run_one(engine, "worker-a", {"extract": seen.append})
    assert [job.payload for job in seen] == [{"path": "originals/fake.pdf"}]
    row = job_row(engine, job_id)
    assert (row["status"], row["attempts"], row["locked_by"], row["error"]) == (
        "done",
        1,
        "worker-a",
        None,
    )
    assert row["locked_at"] is not None
    assert not run_one(engine, "worker-a", {"extract": seen.append})


def test_failing_handler_marks_the_job_failed_with_a_non_sensitive_error(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    (job_id,) = queue_jobs(engine, "ocr")

    def fail(job: Job) -> None:
        raise ValueError(f"cannot parse {FAKE_SECRET}")

    assert run_one(engine, "worker-a", {"ocr": fail})
    row = job_row(engine, job_id)
    assert (row["status"], row["error"]) == ("failed", "Unexpected error (ValueError)")
    assert FAKE_SECRET not in caplog.text
    # A failed job is not retried.
    assert not run_one(engine, "worker-a", {"ocr": fail})
    assert job_row(engine, job_id)["attempts"] == 1


def test_job_error_message_is_recorded(engine: Engine) -> None:
    (job_id,) = queue_jobs(engine, "render")

    def fail(job: Job) -> None:
        raise JobError("Unsupported file format")

    run_one(engine, "worker-a", {"render": fail})
    assert job_row(engine, job_id)["error"] == "Unsupported file format"


def test_long_job_error_message_is_truncated(engine: Engine) -> None:
    (job_id,) = queue_jobs(engine, "render")

    def fail(job: Job) -> None:
        raise JobError("x" * (MAX_ERROR_LENGTH + 100))

    run_one(engine, "worker-a", {"render": fail})
    assert job_row(engine, job_id)["error"] == "x" * MAX_ERROR_LENGTH


def test_worker_cannot_finish_a_job_it_did_not_claim(engine: Engine) -> None:
    (job_id,) = queue_jobs(engine, "extract")
    job = claim_job(engine, "worker-a")
    assert job is not None
    finish_job(engine, job, "worker-b", "done")
    assert job_row(engine, job_id)["status"] == "running"


def test_unknown_kind_is_rejected(engine: Engine) -> None:
    with pytest.raises(IntegrityError, match="jobs_kind_check"):
        queue_jobs(engine, "download")


def test_job_without_a_handler_fails(engine: Engine) -> None:
    (job_id,) = queue_jobs(engine, "render")
    run_one(engine, "worker-a", {})
    row = job_row(engine, job_id)
    assert (row["status"], row["error"]) == (
        "failed",
        "No handler for job kind 'render'",
    )


def test_job_is_not_claimed_before_run_after(engine: Engine) -> None:
    queue_jobs(engine, "extract", delay=timedelta(hours=1))
    assert claim_job(engine, "worker-a") is None


def test_run_processes_jobs_until_stopped(engine: Engine) -> None:
    job_ids = queue_jobs(engine, "extract", "extract", "extract")
    stop = threading.Event()
    seen: list[int] = []

    def handle(job: Job) -> None:
        seen.append(job.id)
        if len(seen) == len(job_ids):
            stop.set()

    run(engine, "worker-a", stop, {"extract": handle}, poll_interval=0.01)
    assert seen == job_ids
    assert [job_row(engine, job_id)["status"] for job_id in job_ids] == ["done"] * 3


def test_run_calls_on_idle_only_when_no_job_is_due(engine: Engine) -> None:
    job_ids = queue_jobs(engine, "extract", "extract")
    stop = threading.Event()
    events: list[str] = []

    def idle() -> bool:
        events.append("idle")
        stop.set()
        return False

    run(
        engine,
        "worker-a",
        stop,
        {"extract": lambda job: events.append("job")},
        poll_interval=0.01,
        on_idle=idle,
    )
    # The OCR child kept between a file's batches is closed only when idle (T101).
    assert events == ["job"] * len(job_ids) + ["idle"]


def test_run_looks_for_a_job_at_once_while_there_is_idle_work(engine: Engine) -> None:
    stop = threading.Event()
    steps: list[int] = []

    def idle() -> bool:
        steps.append(len(steps))
        if len(steps) == 3:
            queue_jobs(engine, "extract")
        return True

    run(
        engine,
        "worker-a",
        stop,
        {"extract": lambda job: stop.set()},
        # The test would hang if the loop waited between two steps.
        poll_interval=3600,
        on_idle=idle,
    )
    assert steps == [0, 1, 2]


def file_id(engine: Engine) -> int:
    with engine.connect() as connection:
        found: int = connection.execute(
            select(files.c.id).where(files.c.url == FILE_URL)
        ).scalar_one()
    return found


def test_jobs_are_claimed_by_priority_then_age(engine: Engine) -> None:
    kinds: list[JobKind] = ["ocr", "ocr", "render", "extract", "render"]
    with engine.begin() as connection:
        ids = [
            queue_job(connection, kind=kind, file_id=file_id(engine), payload={})
            for kind in kinds
        ]
    claimed = []
    while (job := claim_job(engine, "worker-a")) is not None:
        claimed.append(job.id)
    # Extraction first, then renders for a waiting view_page, then OCR batches; the
    # oldest first within a priority (T101).
    assert claimed == [ids[3], ids[2], ids[4], ids[0], ids[1]]
    assert [job_row(engine, job_id)["priority"] for job_id in ids] == [2, 2, 1, 0, 1]


def test_a_due_ocr_batch_is_claimed_before_a_later_extract(engine: Engine) -> None:
    (later,) = queue_jobs(engine, "extract", delay=timedelta(hours=1))
    with engine.begin() as connection:
        ocr = queue_job(connection, kind="ocr", file_id=file_id(engine), payload={})
    job = claim_job(engine, "worker-a")
    assert job is not None and job.id == ocr
    assert claim_job(engine, "worker-a") is None
    assert job_row(engine, later)["status"] == "queued"


def test_migration_0017_sets_the_priority_of_existing_jobs(engine: Engine) -> None:
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0016")
            connection.execute(
                text(
                    "INSERT INTO jobs (kind, file_id, payload)"
                    " SELECT kind, (SELECT id FROM files), '{}'::jsonb"
                    " FROM unnest(ARRAY['ocr', 'render', 'extract']) AS kind"
                )
            )
            command.upgrade(config, "0017")
            priorities: dict[str, int] = dict(
                connection.execute(text("SELECT kind, priority FROM jobs")).all()
            )
            command.downgrade(config, "0016")
            columns = {
                column["name"] for column in inspect(connection).get_columns("jobs")
            }
    finally:
        upgrade_to_head(engine)

    assert priorities == {"extract": 0, "render": 1, "ocr": 2}
    assert "priority" not in columns
