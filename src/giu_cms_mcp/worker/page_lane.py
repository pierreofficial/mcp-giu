"""The render lane: draws the pages students wait for, beside the worker's other work
(T149).

A thread that claims `render` jobs only, so a page doesn't wait for the OCR batch or the
extraction that is running. It takes the queued pages of one document together and draws
them in one child process that is already started (`worker.render.PageDrawer`). The
worker's background children are paused meanwhile (`worker.background`), because the
container has one CPU.

A PowerPoint deck is converted to PDF first, once per deck, which takes seconds. That
runs in a second thread, so the pages of other files are drawn meanwhile.
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.config import JobLease
from giu_cms_mcp.store.jobs import Job, claim_page_jobs, finish_job
from giu_cms_mcp.worker.background import background
from giu_cms_mcp.worker.errors import safe_error
from giu_cms_mcp.worker.lease import LeaseRenewal
from giu_cms_mcp.worker.render import PageDrawer, render_target

POLL_SECONDS = 1.0
# How long the last document's child is kept for its next pages.
KEEP_SECONDS = 60.0

logger = logging.getLogger(__name__)


class Batch(NamedTuple):
    """Claimed jobs for pages of one document, with their lease."""

    document: tuple[int, str]
    jobs: list[Job]
    lease: LeaseRenewal


class PageLane:
    def __init__(
        self,
        engine: Engine,
        worker: str,
        drawer: PageDrawer,
        lease: JobLease,
        poll_seconds: float = POLL_SECONDS,
        stop: threading.Event | None = None,
    ) -> None:
        """`stop` is the worker's own: once it is set, no more pages are claimed, also
        while the worker's main loop finishes its job."""
        self._engine = engine
        self._worker = worker
        self._drawer = drawer
        self._lease = lease
        self._poll_seconds = poll_seconds
        self._stop = stop or threading.Event()
        self._wake = threading.Event()
        self._converting = 0
        self._converted: deque[Batch] = deque()
        self._converter = ThreadPoolExecutor(1, thread_name_prefix="convert-deck")
        self._thread = threading.Thread(target=self._run, name="page-lane")

    def start(self) -> None:
        self._thread.start()

    def wake(self) -> None:
        """A page may be waiting: look now, not at the next poll."""
        self._wake.set()

    def close(self) -> None:
        """Finish the pages already claimed, then stop."""
        self._stop.set()
        self._wake.set()
        self._thread.join()
        self._converter.shutdown()

    def _run(self) -> None:
        try:
            while True:
                self._wake.clear()
                try:
                    if self._run_next():
                        continue
                    if not self._stop.is_set():
                        self._drawer.start_spare()
                        self._drawer.drop_unused(KEEP_SECONDS)
                # The database or the memory may be short for a moment; nothing else
                # draws pages, so the lane must go on.
                except Exception as exc:  # noqa: BLE001
                    logger.warning("page_lane_failed", extra={"error": safe_error(exc)})
                if self._stop.is_set() and not self._converting:
                    return
                self._wake.wait(self._poll_seconds)
        finally:
            self._drawer.close()

    def _run_next(self) -> bool:
        """Do the next batch, if there is one."""
        if self._converted:
            batch = self._converted.popleft()
            self._converting -= 1
            self._draw(batch)
            return True
        if self._stop.is_set():
            return False
        jobs = claim_page_jobs(self._engine, self._worker)
        if not jobs:
            return False
        lease = LeaseRenewal(
            self._engine, jobs, self._worker, self._lease.heartbeat_seconds
        )
        batch = Batch(document_of(jobs[0]), jobs, lease)
        lease.__enter__()
        try:
            pages = self._pages(batch)
            deck = self._drawer.deck_to_convert(*batch.document, list(pages))
        except BaseException:
            # The jobs run again once their lease has expired.
            lease.__exit__(None, None, None)
            raise
        if deck is None:
            self._draw(batch)
        else:
            self._converting += 1
            self._converter.submit(self._convert, batch, deck)
        return True

    def _convert(self, batch: Batch, deck: bytes) -> None:
        try:
            with background.paused():
                self._drawer.convert(deck)
        except Exception as exc:  # noqa: BLE001
            # Drawing tries again and records the error.
            logger.warning("deck_conversion_failed", extra={"error": safe_error(exc)})
        finally:
            self._converted.append(batch)
            self._wake.set()

    def _pages(self, batch: Batch) -> dict[int, list[Job]]:
        """The jobs by page number. A job that names no page fails here."""
        pages: dict[int, list[Job]] = {}
        for job in list(batch.jobs):
            try:
                _, page_no = render_target(job.payload)
            except Exception as exc:  # noqa: BLE001
                self._finish(batch, [job], exc)
            else:
                pages.setdefault(page_no, []).append(job)
        return pages

    def _draw(self, batch: Batch) -> None:
        started = time.monotonic()
        try:
            pages = self._pages(batch)
            if not pages:
                return
            try:
                with background.paused():
                    results = self._drawer.draw(*batch.document, sorted(pages))
                    for page_no, error in results:
                        self._finish(batch, pages[page_no], error)
            except SQLAlchemyError:
                # Not the pages' fault: the jobs left run again once their lease has
                # expired.
                raise
            except Exception as exc:  # noqa: BLE001
                self._finish(batch, list(batch.jobs), exc)
            logger.info(
                "pages_drawn",
                extra={
                    "file_id": batch.document[0],
                    "pages": len(pages),
                    "seconds": round(time.monotonic() - started, 2),
                },
            )
        finally:
            batch.lease.__exit__(None, None, None)

    def _finish(
        self, batch: Batch, jobs: Sequence[Job], error: Exception | None
    ) -> None:
        for job in jobs:
            batch.jobs.remove(job)
            batch.lease.release(job)
            if error is None:
                finish_job(self._engine, job, self._worker, "done")
                continue
            message = safe_error(error)
            logger.warning(
                "job_failed",
                extra={"job_id": job.id, "kind": job.kind, "error": message},
            )
            finish_job(self._engine, job, self._worker, "failed", message)


def document_of(job: Job) -> tuple[int, str]:
    return job.file_id, str(job.payload.get("inner_path", ""))
