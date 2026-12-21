"""The `jobs` table: work the web process queues for the worker (D09).

The payload holds volume paths and page ranges, never credentials. A job is claimed
with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never get the same job.
Jobs are claimed by `priority` first (lower first: extraction, then rendering for a
waiting `view_page`, then OCR batches; T101), then by due time, then by id.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    Column,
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

metadata = MetaData()

# Mirrors migrations 0002 and 0017; Core only, no ORM.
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
    Column("error", Text),
)


JobKind = Literal["extract", "render", "ocr"]

# Lower is claimed first (T101 Q4, Q5). Every render job today comes from a waiting
# `view_page`, so it runs before OCR batches: `view_page` waits at most one batch.
JOB_PRIORITY: dict[JobKind, int] = {"extract": 0, "render": 1, "ocr": 2}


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
) -> int:
    """Queue a job for `file_id`, due now, in the caller's transaction; return its ID.

    The job gets its kind's priority. `payload` holds volume paths and page ranges
    only, never credentials.
    """
    job_id: int = connection.execute(
        insert(jobs)
        .values(
            kind=kind,
            priority=JOB_PRIORITY[kind],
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


def finish_job(
    engine: Engine,
    job: Job,
    worker_id: str,
    status: Literal["done", "failed"],
    error: str | None = None,
) -> None:
    """Record the outcome of a job this worker claimed. `error` must be non-sensitive."""
    with engine.begin() as connection:
        connection.execute(
            update(jobs)
            .where(
                jobs.c.id == job.id,
                jobs.c.status == "running",
                jobs.c.locked_by == worker_id,
            )
            .values(status=status, error=error)
        )
