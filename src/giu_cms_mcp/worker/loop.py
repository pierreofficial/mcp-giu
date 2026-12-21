"""The worker process: claims jobs, runs the handler for each job's kind, records the outcome.

It processes bytes the web process already downloaded and has no code path to the CMS
client and no credentials (D09). `job_handlers` maps each job kind to its handler;
`extract` is added by T030, and `ocr` and `render` by later tasks. Between jobs it also
runs the hourly retention sweep (T058), which deletes rows only.
"""

import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from functools import partial
from types import FrameType

from sqlalchemy import Engine

from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.cache import delete_expired_entries
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.jobs import Job, claim_job, finish_job
from giu_cms_mcp.store.vault import delete_expired_connections
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.errors import JobError, safe_error
from giu_cms_mcp.worker.extract import handle_extract
from giu_cms_mcp.worker.ocr import OcrProcess, handle_ocr
from giu_cms_mcp.worker.render import handle_render
from giu_cms_mcp.worker.settings import load_worker_settings

Handler = Callable[[Job], None]
Clock = Callable[[], datetime]

POLL_INTERVAL_SECONDS = 1.0
RETENTION_SWEEP_INTERVAL = timedelta(hours=1)

logger = logging.getLogger(__name__)


def job_handlers(
    engine: Engine, store: FileStore, ocr_process: OcrProcess | None = None
) -> dict[str, Handler]:
    """The handler for each job kind, bound to the database and the file store. With
    `ocr_process`, a file's OCR batches share its child (T101)."""
    return {
        "extract": partial(handle_extract, engine, store),
        "ocr": partial(handle_ocr, engine, store, process=ocr_process),
        "render": partial(handle_render, engine, store),
    }


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_one(engine: Engine, worker: str, handlers: Mapping[str, Handler]) -> bool:
    """Claim one due job and run it. Returns `False` when there was no job to claim."""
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
    """Runs `delete_expired_connections` at most once per `interval` (T058), then
    deletes expired per-user cache entries (T041).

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
        # A failed sweep is retried at the next interval; it must not stop the jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("Retention sweep failed: %s", safe_error(exc))
            return None
        logger.info(
            "Retention sweep deleted %d expired connection(s) and %d expired cache "
            "entries",
            deleted,
            entries,
        )
        return deleted


def run(
    engine: Engine,
    worker: str,
    stop: threading.Event,
    handlers: Mapping[str, Handler],
    poll_interval: float = POLL_INTERVAL_SECONDS,
    clock: Clock = utc_now,
    on_idle: Callable[[], None] | None = None,
) -> None:
    """Run jobs, and the retention sweep when due, until `stop` is set. The job in
    progress is finished first. `on_idle` runs each time there is no job to claim."""
    sweep = RetentionSweep(engine, clock)
    while not stop.is_set():
        sweep.run_if_due()
        if not run_one(engine, worker, handlers):
            if on_idle is not None:
                on_idle()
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
    store = FileStore.from_environ(environ)
    worker = worker_id()
    logger.info("worker_started", extra={"worker": worker})
    ocr_process = OcrProcess()
    try:
        run(
            engine,
            worker,
            stop,
            job_handlers(engine, store, ocr_process),
            on_idle=ocr_process.close,
        )
    finally:
        ocr_process.close()
        engine.dispose()
    logger.info("worker_stopped", extra={"worker": worker})
    return 0
