"""The worker process: claims jobs, runs the handler for each job's kind, records the outcome.

It processes bytes the web process already downloaded and has no code path to the CMS
client and no credentials (D09). `job_handlers` maps each job kind to its handler;
`extract` is added by T030, and `ocr` and `render` by later tasks. Between jobs it also
runs the hourly retention sweep (T058), which deletes rows only, the reclaim of jobs
left `running` by a worker that died (T110), and the usage totals for the owner's
dashboard (T142). With no job to run it chooses and draws the important pages of
stored files (`worker.visuals`, T145), then reads files stored before the extraction
changed again (`worker.reextract`, T144). While a job runs, a thread renews its lease,
so a live job is never reclaimed however long it takes.

What a student waits for comes first (T149):

- Pages for `view_page` are drawn by a thread of their own (`worker.page_lane`).
- New files are read before anything else here, also between two pages of an OCR batch.
- A new file's first important images are drawn next, before its OCR goes on.
- A new job wakes the worker (`worker.listen`); it also looks every second.
"""

import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from functools import partial
from types import FrameType

from sqlalchemy import Engine

from giu_cms_mcp.config import ConfigError, JobLease, load_job_lease
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.cache import delete_expired_entries
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.jobs import (
    JOB_PRIORITY,
    Job,
    JobKind,
    Reclaim,
    claim_job,
    finish_job,
    reclaim_stale_jobs,
)
from giu_cms_mcp.store.notifications import (
    delete_expired_link_codes,
    delete_old_sent_log,
)
from giu_cms_mcp.store.usage import UsageCounts, count_usage
from giu_cms_mcp.store.vault import delete_expired_connections
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.errors import JobError, safe_error
from giu_cms_mcp.worker.extract import handle_extract
from giu_cms_mcp.worker.lease import LeaseRenewal
from giu_cms_mcp.worker.listen import JobListener
from giu_cms_mcp.worker.ocr import OcrProcess, handle_ocr
from giu_cms_mcp.worker.page_lane import PageLane
from giu_cms_mcp.worker.reextract import START_DELAY_SECONDS, Reextraction
from giu_cms_mcp.worker.render import PageDrawer, handle_render
from giu_cms_mcp.worker.settings import load_worker_settings
from giu_cms_mcp.worker.visuals import FirstImages, LectureImages

Handler = Callable[[Job], None]
Clock = Callable[[], datetime]

POLL_INTERVAL_SECONDS = 1.0
RETENTION_SWEEP_INTERVAL = timedelta(hours=1)
RECLAIM_INTERVAL = timedelta(seconds=60)
USAGE_SNAPSHOT_INTERVAL = timedelta(minutes=10)
DEFAULT_JOB_LEASE = JobLease()

# Drawn by the page lane, not by the main loop.
LANE_KINDS: tuple[JobKind, ...] = ("render",)

logger = logging.getLogger(__name__)


def job_handlers(
    engine: Engine,
    store: FileStore,
    ocr_process: OcrProcess | None = None,
    between_ocr: Callable[[Job], None] | None = None,
) -> dict[str, Handler]:
    """The handler for each job kind, bound to the database and the file store. With
    `ocr_process`, a file's OCR batches share its child (T101). `between_ocr` is called
    with the running job before each page and image an OCR batch reads (T149)."""

    def run_ocr(job: Job) -> None:
        between = None if between_ocr is None else partial(between_ocr, job)
        handle_ocr(engine, store, job, process=ocr_process, between=between)

    return {
        "extract": partial(handle_extract, engine, store),
        "ocr": run_ocr,
        "render": partial(handle_render, engine, store),
    }


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_one(
    engine: Engine,
    worker: str,
    handlers: Mapping[str, Handler],
    lease: JobLease = DEFAULT_JOB_LEASE,
    *,
    skip_kinds: Collection[JobKind] = (),
    max_priority: int | None = None,
    skip_file: int | None = None,
) -> bool:
    """Claim one due job and run it, renewing its lease meanwhile. Returns `False`
    when there was no job to claim. The last arguments are `claim_job`'s."""
    job = claim_job(
        engine,
        worker,
        skip_kinds=skip_kinds,
        max_priority=max_priority,
        skip_file=skip_file,
    )
    if job is None:
        return False
    try:
        handler = handlers.get(job.kind)
        if handler is None:
            raise JobError(f"No handler for job kind {job.kind!r}")
        with LeaseRenewal(engine, [job], worker, lease.heartbeat_seconds):
            handler(job)
    # A handler failure of any type must mark the job failed, not stop the worker.
    except Exception as exc:  # noqa: BLE001
        error = safe_error(exc)
        logger.warning(
            "job_failed", extra={"job_id": job.id, "kind": job.kind, "error": error}
        )
        finish_job(engine, job, worker, "failed", error)
    else:
        finish_job(engine, job, worker, "done")
    return True


def run_between_ocr(run_next: Callable[[Job], bool], job: Job) -> None:
    """`run_next` for the running OCR `job` until it has nothing more to do. The database
    may be away for a moment, which must not fail the batch."""
    try:
        while run_next(job):
            pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("between_ocr_failed", extra={"error": safe_error(exc)})


def utc_now() -> datetime:
    return datetime.now(UTC)


class RetentionSweep:
    """Runs `delete_expired_connections` at most once per `interval` (T058), then
    deletes expired per-user cache entries (T041), expired Telegram link codes with
    any pending notifications copy, and sent-log rows older than 90 days (T113).

    Every worker runs it; overlapping runs are safe because each connection row is
    deleted by one transaction only, and a user is deleted under its row lock once
    it has no connection left. Only the count is logged, never an ID.
    """

    def __init__(
        self,
        engine: Engine,
        clock: Clock = utc_now,
        interval: timedelta = RETENTION_SWEEP_INTERVAL,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._interval = interval
        self._last_run: datetime | None = None

    def run_if_due(self) -> int | None:
        """Sweep if due. Returns how many connections were deleted, or `None` when
        the sweep was not due or failed."""
        now = self._clock()
        last = self._last_run
        # A clock set back also makes it due, so a jump can't postpone it for long.
        if last is not None and last <= now < last + self._interval:
            return None
        self._last_run = now
        try:
            deleted = delete_expired_connections(self._engine, now)
            entries = delete_expired_entries(self._engine, now)
            codes = delete_expired_link_codes(self._engine, now)
            sent = delete_old_sent_log(self._engine, now)
        # A failed sweep is retried at the next interval; it must not stop the jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("Retention sweep failed: %s", safe_error(exc))
            return None
        logger.info(
            "Retention sweep deleted %d expired connection(s), %d expired cache "
            "entries, %d expired link code(s) with %d pending notifications "
            "copy(ies), and %d old sent-log row(s)",
            deleted,
            entries,
            codes.codes,
            codes.copies,
            sent,
        )
        return deleted


class StaleJobReclaim:
    """Runs `reclaim_stale_jobs` at most once per `interval`, the first time at
    once, so jobs left by a worker that died are found at startup (T110).

    Every worker runs it; overlapping runs are safe because each job row is
    reclaimed under its row lock by one transaction only.
    """

    def __init__(
        self,
        engine: Engine,
        lease: JobLease = DEFAULT_JOB_LEASE,
        clock: Clock = utc_now,
        interval: timedelta = RECLAIM_INTERVAL,
    ) -> None:
        self._engine = engine
        self._lease = lease
        self._clock = clock
        self._interval = interval
        self._last_run: datetime | None = None

    def run_if_due(self) -> Reclaim | None:
        """Reclaim if due. Returns the jobs queued again and failed, or `None` when
        it was not due or failed."""
        now = self._clock()
        last = self._last_run
        if last is not None and last <= now < last + self._interval:
            return None
        self._last_run = now
        try:
            reclaim = reclaim_stale_jobs(
                self._engine, self._lease.lease_seconds, self._lease.max_attempts
            )
        # A failed reclaim is tried again at the next interval; it must not stop the
        # jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("job_reclaim_failed", extra={"error": safe_error(exc)})
            return None
        for job in reclaim.requeued:
            logger.warning("job_reclaimed", extra={"job_id": job.id, "kind": job.kind})
        for job in reclaim.failed:
            logger.warning("job_abandoned", extra={"job_id": job.id, "kind": job.kind})
        return reclaim


class UsageSnapshot:
    """Logs `usage_snapshot`, totals of students and connections, at most once per
    `interval`, the first time at once (T142). Only totals are logged, never an ID.

    Every worker logs its own, so readers take the latest or the highest value in a
    period, never a sum.
    """

    def __init__(
        self,
        engine: Engine,
        clock: Clock = utc_now,
        interval: timedelta = USAGE_SNAPSHOT_INTERVAL,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._interval = interval
        self._last_run: datetime | None = None

    def run_if_due(self) -> UsageCounts | None:
        """Log the totals if due. Returns them, or `None` when it was not due or
        failed."""
        now = self._clock()
        last = self._last_run
        if last is not None and last <= now < last + self._interval:
            return None
        self._last_run = now
        try:
            counts = count_usage(self._engine, now)
        # A failed count is tried again at the next interval; it must not stop the
        # jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("usage_snapshot_failed", extra={"error": type(exc).__name__})
            return None
        logger.info("usage_snapshot", extra=asdict(counts))
        return counts


def run(
    engine: Engine,
    worker: str,
    stop: threading.Event,
    handlers: Mapping[str, Handler],
    poll_interval: float = POLL_INTERVAL_SECONDS,
    clock: Clock = utc_now,
    on_idle: Callable[[], bool] | None = None,
    lease: JobLease = DEFAULT_JOB_LEASE,
    *,
    skip_kinds: Collection[JobKind] = (),
    first_images: Callable[[], bool] | None = None,
    wake: threading.Event | None = None,
) -> None:
    """Run jobs, and the retention sweep, the stale job reclaim and the usage snapshot
    when due, until `stop` is set. The job in progress is finished first. `on_idle`
    runs each time there is no job to claim, and returns whether it has more to do:
    then the next job is looked for at once.

    `skip_kinds` are left to another thread. `first_images` runs like `on_idle`, but
    after the new files' extraction and before every other job. `wake` ends a wait
    early."""
    sweep = RetentionSweep(engine, clock)
    reclaim = StaleJobReclaim(engine, lease, clock)
    snapshot = UsageSnapshot(engine, clock)
    waiting = stop if wake is None else wake
    while not stop.is_set():
        if wake is not None:
            wake.clear()
        sweep.run_if_due()
        reclaim.run_if_due()
        snapshot.run_if_due()
        if first_images is not None:
            if run_one(
                engine,
                worker,
                handlers,
                lease,
                skip_kinds=skip_kinds,
                max_priority=JOB_PRIORITY["extract"],
            ):
                continue
            if first_images():
                continue
        if run_one(engine, worker, handlers, lease, skip_kinds=skip_kinds):
            continue
        if on_idle is None or not on_idle():
            waiting.wait(poll_interval)


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu worker`: runs until SIGTERM or SIGINT."""
    try:
        settings = load_worker_settings(environ)
        lease = load_job_lease(environ)
    except ConfigError as exc:
        print(f"mcp-giu worker: {exc}", file=sys.stderr)
        return 1
    configure_logging("worker")

    stop, wake = threading.Event(), threading.Event()

    def request_stop(signum: int, frame: FrameType | None) -> None:
        # Only `stop`, which no thread waits for: setting an event that the interrupted
        # main thread is using can block for ever. The loops look at it each second.
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    engine = create_engine(settings)
    store = FileStore.from_environ(environ)
    worker = worker_id()
    logger.info("worker_started", extra={"worker": worker})
    ocr_process = OcrProcess()
    first_images = FirstImages(engine, store)
    lecture_images = LectureImages(engine, store)
    reextraction = Reextraction(engine, store, start_delay=START_DELAY_SECONDS)

    def on_idle() -> bool:
        ocr_process.close()
        return lecture_images.run_next() or reextraction.run_next()

    def next_before_ocr(job: Job) -> bool:
        """The next work that goes before a page of the OCR batch `job`, if any. Another
        version of the file it reads waits for the batch."""
        return not stop.is_set() and (
            run_one(
                engine,
                worker,
                handlers,
                lease,
                skip_kinds=LANE_KINDS,
                max_priority=JOB_PRIORITY["extract"],
                skip_file=job.file_id,
            )
            or first_images.run_next()
        )

    between_ocr = partial(run_between_ocr, next_before_ocr)
    handlers = job_handlers(engine, store, ocr_process, between_ocr)
    drawer = PageDrawer(engine, store, keep_spare=True)
    page_lane = PageLane(engine, worker, drawer, lease, stop=stop)

    def on_job(kind: str) -> None:
        if kind == "render":
            page_lane.wake()
        else:
            wake.set()

    listener = JobListener(engine, on_job)
    page_lane.start()
    listener.start()
    try:
        run(
            engine,
            worker,
            stop,
            handlers,
            on_idle=on_idle,
            lease=lease,
            skip_kinds=LANE_KINDS,
            first_images=first_images.run_next,
            wake=wake,
        )
    finally:
        listener.close()
        page_lane.close()
        first_images.close()
        ocr_process.close()
        lecture_images.close()
        engine.dispose()
    logger.info("worker_stopped", extra={"worker": worker})
    return 0
