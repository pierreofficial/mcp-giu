"""The `jobs` table: work the web process queues for the worker (D09).

The payload holds volume paths and page ranges, never credentials. A job is claimed
with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never get the same job.
Jobs are claimed by `priority` first (lower first: extraction, then rendering for a
waiting `view_page`, then OCR batches; T101), then by due time, then by id.

While a worker runs a job it renews the job's lease (`heartbeat_at`). A `running`
job whose lease expired was left by a worker that died: `reclaim_stale_jobs` queues
it again, or fails it after too many claims (T110).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    Column,
    ColumnElement,
    Connection,
    DateTime,
    Engine,
    Integer,
    MetaData,
    SmallInteger,
    Table,
    Text,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

from giu_cms_mcp.store.files import files, page_text_sha256

metadata = MetaData()

# Mirrors migrations 0002, 0017 and 0018; Core only, no ORM.
jobs = Table(
    "jobs",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("priority", SmallInteger, nullable=False),
    Column("file_id", BigInteger, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("run_after", DateTime(timezone=True), nullable=False),
    Column("locked_at", DateTime(timezone=True)),
    Column("locked_by", Text),
    Column("heartbeat_at", DateTime(timezone=True)),
    Column("error", Text),
)


JobKind = Literal["extract", "render", "ocr"]

# Lower is claimed first (T101 Q4, Q5). Every render job today comes from a waiting
# `view_page`, so it runs before OCR batches: `view_page` waits at most one batch.
JOB_PRIORITY: dict[JobKind, int] = {"extract": 0, "render": 1, "ocr": 2}
# Work no student waits for: old files read again (T144).
BACKGROUND_PRIORITY = 3


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    file_id: int
    payload: dict[str, Any]
    attempts: int


def queue_job(
    connection: Connection,
    *,
    kind: JobKind,
    file_id: int,
    payload: Mapping[str, Any],
    priority: int | None = None,
) -> int:
    """Queue a job for `file_id`, due now, in the caller's transaction; return its ID.

    The job gets its kind's priority unless `priority` is given. `payload` holds volume paths and page ranges
    only, never credentials.
    """
    job_id: int = connection.execute(
        insert(jobs)
        .values(
            kind=kind,
            priority=JOB_PRIORITY[kind] if priority is None else priority,
            file_id=file_id,
            payload=dict(payload),
        )
        .returning(jobs.c.id)
    ).scalar_one()
    return job_id


def claim_job(engine: Engine, worker_id: str) -> Job | None:
    """Mark the first due `queued` job `running` for `worker_id` and return it.

    The first job is the one with the lowest priority, then the oldest `run_after`,
    then the lowest id. Rows locked by another worker's claim are skipped, not waited
    for. Returns `None` when no job is due. The claim commits at once, so the job's
    work runs outside it.
    """
    candidate = (
        select(jobs.c.id)
        .where(jobs.c.status == "queued", jobs.c.run_after <= func.now())
        .order_by(jobs.c.priority, jobs.c.run_after, jobs.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    claim = (
        update(jobs)
        .where(jobs.c.id == candidate)
        .values(
            status="running",
            attempts=jobs.c.attempts + 1,
            locked_at=func.now(),
            locked_by=worker_id,
            heartbeat_at=func.now(),
            error=None,
        )
        .returning(
            jobs.c.id, jobs.c.kind, jobs.c.file_id, jobs.c.payload, jobs.c.attempts
        )
    )
    with engine.begin() as connection:
        row = connection.execute(claim).one_or_none()
    if row is None:
        return None
    return Job(
        id=row.id,
        kind=row.kind,
        file_id=row.file_id,
        payload=row.payload,
        attempts=row.attempts,
    )


def _held_by(job: Job, worker_id: str) -> tuple[ColumnElement[bool], ...]:
    """The row is still this claim of `job`: running, held by `worker_id`, and not
    claimed again since. `attempts` tells apart two claims by the same worker ID
    (a container restarted with the same hostname and pid)."""
    return (
        jobs.c.id == job.id,
        jobs.c.status == "running",
        jobs.c.locked_by == worker_id,
        jobs.c.attempts == job.attempts,
    )


def renew_job_lease(engine: Engine, job: Job, worker_id: str) -> bool:
    """Renew the lease of a job this worker runs. Returns `False` when the job is no
    longer this worker's claim (it was reclaimed), so the lease can't be renewed."""
    with engine.begin() as connection:
        result = connection.execute(
            update(jobs)
            .where(*_held_by(job, worker_id))
            .values(heartbeat_at=func.now())
        )
    return result.rowcount == 1


def finish_job(
    engine: Engine,
    job: Job,
    worker_id: str,
    status: Literal["done", "failed"],
    error: str | None = None,
) -> None:
    """Record the outcome of a job this worker claimed. `error` must be non-sensitive.

    Nothing changes when the job is no longer this claim: it was reclaimed and
    belongs to a later claim now (T110).
    """
    with engine.begin() as connection:
        connection.execute(
            update(jobs)
            .where(*_held_by(job, worker_id))
            .values(status=status, error=error)
        )


def abandoned_error(max_attempts: int) -> str:
    """The error of a job failed after `max_attempts` claims that never finished. It
    is shown to the student by `read_file` (T110 Q3)."""
    return (
        f"The worker stopped {max_attempts} times while reading this file, "
        "so it was not tried again."
    )


@dataclass(frozen=True)
class ReclaimedJob:
    id: int
    kind: str


@dataclass(frozen=True)
class Reclaim:
    """The outcome of `reclaim_stale_jobs`."""

    requeued: Sequence[ReclaimedJob]
    failed: Sequence[ReclaimedJob]


def reclaim_stale_jobs(
    engine: Engine, lease_seconds: int, max_attempts: int
) -> Reclaim:
    """Queue again the `running` jobs whose lease is older than `lease_seconds`, or
    fail those already claimed `max_attempts` times (T110).

    A failed `extract` or `ocr` job also fails its file, if still queued or
    processing, and the file's queued OCR batches, as a failing OCR batch does. Rows
    locked by a lease renewal or a claim are skipped and seen on the next run, so
    overlapping runs on several workers never reclaim one job twice. Rows claimed
    before migration 0018 have no `heartbeat_at` and use `locked_at`.
    """
    stale = (
        jobs.c.status == "running",
        func.coalesce(jobs.c.heartbeat_at, jobs.c.locked_at)
        < func.now() - timedelta(seconds=lease_seconds),
    )
    with engine.begin() as connection:
        rows = connection.execute(
            select(jobs.c.id, jobs.c.attempts)
            .where(*stale)
            .order_by(jobs.c.id)
            .with_for_update(skip_locked=True)
        ).all()
        if not rows:
            return Reclaim(requeued=[], failed=[])
        retry = [row.id for row in rows if row.attempts < max_attempts]
        give_up = [row.id for row in rows if row.attempts >= max_attempts]
        requeued = connection.execute(
            update(jobs)
            .where(jobs.c.id.in_(retry), *stale)
            .values(
                status="queued",
                run_after=func.now(),
                locked_at=None,
                locked_by=None,
                heartbeat_at=None,
            )
            .returning(jobs.c.id, jobs.c.kind)
        ).all()
        error = abandoned_error(max_attempts)
        failed = connection.execute(
            update(jobs)
            .where(jobs.c.id.in_(give_up), *stale)
            .values(status="failed", error=error)
            .returning(jobs.c.id, jobs.c.kind, jobs.c.file_id)
        ).all()
        file_ids = sorted(
            {row.file_id for row in failed if row.kind in ("extract", "ocr")}
        )
        if file_ids:
            connection.execute(
                update(files)
                .where(
                    files.c.id.in_(file_ids),
                    files.c.status.in_(("queued", "processing")),
                )
                .values(status="failed", error=error)
            )
            # A file read again in the background stays `ready`; its last OCR batch
            # would have set the fingerprint.
            connection.execute(
                update(files)
                .where(files.c.id.in_(file_ids), files.c.status == "ready")
                .values(text_sha256=page_text_sha256(files.c.id))
            )
            connection.execute(
                update(jobs)
                .where(
                    jobs.c.file_id.in_(file_ids),
                    jobs.c.kind == "ocr",
                    jobs.c.status == "queued",
                )
                .values(status="failed", error=error)
            )
    return Reclaim(
        requeued=[ReclaimedJob(id=row.id, kind=row.kind) for row in requeued],
        failed=[ReclaimedJob(id=row.id, kind=row.kind) for row in failed],
    )
