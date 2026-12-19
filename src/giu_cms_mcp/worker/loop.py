"""The worker process: claims jobs, runs the handler for each job's kind, records the outcome.

It processes bytes the web process already downloaded and has no code path to the CMS
client and no credentials (D09). Handlers (`extract`, `ocr`, `render`) are registered by
later tasks with `register_handler`. Between jobs it also runs the hourly retention sweep
(T058), which deletes rows only.
"""

import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from types import FrameType

from sqlalchemy import Engine

from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.jobs import Job, claim_job, finish_job
from giu_cms_mcp.store.vault import delete_expired_connections
from giu_cms_mcp.worker.settings import load_worker_settings

Handler = Callable[[Job], None]
Clock = Callable[[], datetime]

POLL_INTERVAL_SECONDS = 1.0
MAX_ERROR_LENGTH = 500
RETENTION_SWEEP_INTERVAL = timedelta(hours=1)

HANDLERS: dict[str, Handler] = {}

logger = logging.getLogger(__name__)


class JobError(Exception):
    """A handler failure whose message is safe to store and log.

    The message must not contain file content, credentials or personal data. Any other
    exception is recorded by its type name only.
    """


def register_handler(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def safe_error(exc: Exception) -> str:
    if isinstance(exc, JobError):
        return str(exc)[:MAX_ERROR_LENGTH]
    # Other messages can quote file content or paths, so only the type is kept.
    return f"Unexpected error ({type(exc).__name__})"


def run_one(
    engine: Engine, worker: str, handlers: Mapping[str, Handler] | None = None
) -> bool:
    """Claim one due job and run it. Returns `False` when there was no job to claim."""
    handlers = HANDLERS if handlers is None else handlers
    job = claim_job(engine, worker)
    if job is None:
        return False
    try:
        handler = handlers.get(job.kind)
        if handler is None:
            raise JobError(f"No handler for job kind {job.kind!r}")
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


def utc_now() -> datetime:
    return datetime.now(UTC)


class RetentionSweep:
    """Runs `delete_expired_connections` at most once per `interval` (T058).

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
        # A failed sweep is retried at the next interval; it must not stop the jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("Retention sweep failed: %s", safe_error(exc))
            return None
        logger.info("Retention sweep deleted %d expired connection(s)", deleted)
        return deleted


def run(
    engine: Engine,
    worker: str,
    stop: threading.Event,
    handlers: Mapping[str, Handler] | None = None,
    poll_interval: float = POLL_INTERVAL_SECONDS,
    clock: Clock = utc_now,
) -> None:
    """Run jobs, and the retention sweep when due, until `stop` is set. The job in
    progress is finished first."""
    sweep = RetentionSweep(engine, clock)
    while not stop.is_set():
        sweep.run_if_due()
        if not run_one(engine, worker, handlers):
            stop.wait(poll_interval)


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu worker`: runs until SIGTERM or SIGINT."""
    try:
        settings = load_worker_settings(environ)
    except ConfigError as exc:
        print(f"mcp-giu worker: {exc}", file=sys.stderr)
        return 1
    configure_logging("worker")

    stop = threading.Event()

    def request_stop(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    engine = create_engine(settings)
    worker = worker_id()
    logger.info("worker_started", extra={"worker": worker})
    try:
        run(engine, worker, stop)
    finally:
        engine.dispose()
    logger.info("worker_stopped", extra={"worker": worker})
    return 0
