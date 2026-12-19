"""The worker process: claims jobs, runs the handler for each job's kind, records the outcome.

It processes bytes the web process already downloaded and has no code path to the CMS
client and no credentials (D09). Handlers (`extract`, `ocr`, `render`) are registered by
later tasks with `register_handler`.
"""

import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Callable, Mapping
from types import FrameType

from sqlalchemy import Engine

from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.jobs import Job, claim_job, finish_job
from giu_cms_mcp.worker.settings import load_worker_settings

Handler = Callable[[Job], None]

POLL_INTERVAL_SECONDS = 1.0
MAX_ERROR_LENGTH = 500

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
        logger.warning("Job %d (%s) failed: %s", job.id, job.kind, error)
        finish_job(engine, job, worker, "failed", error)
    else:
        finish_job(engine, job, worker, "done")
    return True


def run(
    engine: Engine,
    worker: str,
    stop: threading.Event,
    handlers: Mapping[str, Handler] | None = None,
    poll_interval: float = POLL_INTERVAL_SECONDS,
) -> None:
    """Run jobs until `stop` is set. The job in progress is finished first."""
    while not stop.is_set():
        if not run_one(engine, worker, handlers):
            stop.wait(poll_interval)


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu worker`: runs until SIGTERM or SIGINT."""
    try:
        settings = load_worker_settings(environ)
    except ConfigError as exc:
        print(f"mcp-giu worker: {exc}", file=sys.stderr)
        return 1
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )

    stop = threading.Event()

    def request_stop(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    engine = create_engine(settings)
    worker = worker_id()
    logger.info("Worker %s started", worker)
    try:
        run(engine, worker, stop)
    finally:
        engine.dispose()
    logger.info("Worker %s stopped", worker)
    return 0
