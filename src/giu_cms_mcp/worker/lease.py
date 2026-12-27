"""The lease of the jobs this worker runs (T110): renewed while they run, so a live job
is never reclaimed however long it takes."""

import logging
import threading
from collections.abc import Sequence
from types import TracebackType

from sqlalchemy import Engine

from giu_cms_mcp.store.jobs import Job, renew_job_lease
from giu_cms_mcp.worker.errors import safe_error

logger = logging.getLogger(__name__)


class LeaseRenewal:
    """Renews the running `jobs`' lease every `interval` seconds in a daemon thread,
    from entering the block until it ends, or until `release` for one job.

    The handler is not interrupted if a lease is lost (the job was reclaimed): the
    renewal stops, and `finish_job` then changes nothing.
    """

    def __init__(
        self, engine: Engine, jobs: Sequence[Job], worker: str, interval: float
    ) -> None:
        self._engine = engine
        self._jobs = {job.id: job for job in jobs}
        self._worker = worker
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._renew, name="job-lease", daemon=True
        )

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join()

    def release(self, job: Job) -> None:
        """Call it before the job is finished."""
        self._jobs.pop(job.id, None)

    def _renew(self) -> None:
        while self._jobs and not self._stop.wait(self._interval):
            for job in list(self._jobs.values()):
                try:
                    renewed = renew_job_lease(self._engine, job, self._worker)
                # A failed renewal is tried again at the next interval; the lease has
                # room for several.
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "job_lease_renewal_failed",
                        extra={
                            "job_id": job.id,
                            "kind": job.kind,
                            "error": safe_error(exc),
                        },
                    )
                    continue
                if not renewed and self._jobs.pop(job.id, None) is not None:
                    logger.warning(
                        "job_lease_lost", extra={"job_id": job.id, "kind": job.kind}
                    )
