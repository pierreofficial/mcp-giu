"""The `jobs` table: work the web process queues for the worker (D09).

The payload holds volume paths and page ranges, never credentials. A job is claimed
with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never get the same job.
Jobs are claimed by `priority` first (lower first: extraction, then rendering for a
waiting `view_page`, then OCR batches; T101), then by due time, then by id.
The worker has a lane of its own for `render` jobs, which takes the queued pages of one
document together (`claim_page_jobs`, T149). Queueing a job also sends a Postgres
notification, so a waiting worker starts at once; polling still finds every job.

While a worker runs a job it renews the job's lease (`heartbeat_at`). A `running`
job whose lease expired was left by a worker that died: `reclaim_stale_jobs` queues
it again, or fails it after too many claims (T110).
"""

from collections.abc import Collection, Mapping, Sequence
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

# Lower is claimed first (T101 Q4, Q5). Every render job comes from a waiting
# `view_page`, so without the render lane (T149) it still runs before OCR batches.
JOB_PRIORITY: dict[JobKind, int] = {"extract": 0, "render": 1, "ocr": 2}
# Files of a course being loaded that nobody asked for yet (T163), and their OCR: after
# everything a student waits for. `raise_loading_job` moves a file up.
LOADING_PRIORITY = 3
LOADING_OCR_PRIORITY = 4
# Work no student waits for: old files read again (T144).
BACKGROUND_PRIORITY = 5
# The Postgres channel that tells workers about a new job; its payload is the kind.
JOBS_CHANNEL = "giu_jobs"
# Most pages of one document drawn together.
MAX_PAGE_JOBS = 16


DUE = (jobs.c.status == "queued", jobs.c.run_after <= func.now())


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
    # Delivered when the caller's transaction commits.
    connection.execute(select(func.pg_notify(JOBS_CHANNEL, kind)))
    return job_id


def raise_loading_job(connection: Connection, file_id: int) -> None:
    """A student asks for a file queued by course loading: give its jobs the priority
    of a file they opened themselves (T163), also when its text was already read, so
    its first images come next (`first_images`)."""
    raised = connection.execute(
        update(jobs)
        .where(
            jobs.c.file_id == file_id,
            jobs.c.kind == "extract",
            jobs.c.priority == LOADING_PRIORITY,
        )
        .values(
            priority=JOB_PRIORITY["extract"],
            run_after=func.now(),
            payload=jobs.c.payload.op("-")("ocr_priority"),
        )
    )
    # Also when the extraction was raised before: one that was running then queued its
    # OCR jobs afterwards.
    ocr = connection.execute(
        update(jobs)
        .where(
            jobs.c.file_id == file_id,
            jobs.c.kind == "ocr",
            jobs.c.priority == LOADING_OCR_PRIORITY,
        )
        .values(priority=JOB_PRIORITY["ocr"])
    )
    if raised.rowcount or ocr.rowcount:
        connection.execute(select(func.pg_notify(JOBS_CHANNEL, "extract")))


def claim_job(
    engine: Engine,
    worker_id: str,
    *,
    skip_kinds: Collection[JobKind] = (),
    max_priority: int | None = None,
    skip_file: int | None = None,
) -> Job | None:
    """Mark the first due `queued` job `running` for `worker_id` and return it.

    The first job is the one with the lowest priority, then the oldest `run_after`,
    then the lowest id. Rows locked by another worker's claim are skipped, not waited
    for. Returns `None` when no job is due. The claim commits at once, so the job's
    work runs outside it. Jobs of `skip_kinds`, above `max_priority` or of the file
    `skip_file` are left alone.
    """
    wanted = [*DUE]
    if skip_kinds:
        wanted.append(jobs.c.kind.not_in(skip_kinds))
    if max_priority is not None:
        wanted.append(jobs.c.priority <= max_priority)
    if skip_file is not None:
        wanted.append(jobs.c.file_id != skip_file)
    candidate = (
        select(jobs.c.id)
        .where(*wanted)
        .order_by(jobs.c.priority, jobs.c.run_after, jobs.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    with engine.begin() as connection:
        claimed = _claim(connection, jobs.c.id == candidate, worker_id)
    return claimed[0] if claimed else None


def claim_page_jobs(
    engine: Engine, worker_id: str, limit: int = MAX_PAGE_JOBS
) -> list[Job]:
    """Claim the first due `render` job, as `claim_job` does, with the other due ones
    of the same document, at most `limit` in all, so its pages are drawn together
    (T149)."""
    inner_path = func.coalesce(jobs.c.payload["inner_path"].as_string(), "")
    render = (*DUE, jobs.c.kind == "render")
    order = (jobs.c.priority, jobs.c.run_after, jobs.c.id)
    with engine.begin() as connection:
        first = connection.execute(
            select(jobs.c.id, jobs.c.file_id, inner_path.label("inner_path"))
            .where(*render)
            .order_by(*order)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if first is None:
            return []
        ids = connection.execute(
            select(jobs.c.id)
            .where(
                *render,
                jobs.c.file_id == first.file_id,
                inner_path == first.inner_path,
            )
            .order_by(*order)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars()
        claimed = _claim(connection, jobs.c.id.in_(list(ids)), worker_id)
    return sorted(claimed, key=lambda job: job.id)


def _claim(
    connection: Connection, chosen: ColumnElement[bool], worker_id: str
) -> list[Job]:
    rows = connection.execute(
        update(jobs)
        .where(chosen)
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
    ).all()
    return [Job(*row) for row in rows]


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
