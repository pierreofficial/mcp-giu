"""Wakes the worker when a job is queued (T149).

`store.jobs.queue_job` sends a Postgres notification with the job's kind. Without it a
waiting worker would find the job at its next look, up to a second later. It still looks
every second, so a lost connection, or a web version that doesn't notify, only costs
that second.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine

from giu_cms_mcp.store.jobs import JOBS_CHANNEL

LISTEN_SECONDS = 1.0
RETRY_SECONDS = 10.0

logger = logging.getLogger(__name__)


class JobListener:
    """Calls `on_job` with the kind of each new job, in a daemon thread."""

    def __init__(self, engine: Engine, on_job: Callable[[str], None]) -> None:
        self._engine = engine
        self._on_job = on_job
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="job-listener", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2 * LISTEN_SECONDS)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._listen()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "job_listener_failed", extra={"error": type(exc).__name__}
                )
                self._stop.wait(RETRY_SECONDS)

    def _listen(self) -> None:
        with self._engine.connect() as connection:
            driver: Any = connection.connection.driver_connection
            # Not back to the pool afterwards: the session would go on listening.
            connection.detach()
            driver.autocommit = True
            driver.execute(f"LISTEN {JOBS_CHANNEL}")
            while not self._stop.is_set():
                for notification in driver.notifies(timeout=LISTEN_SECONDS):
                    self._on_job(notification.payload)
