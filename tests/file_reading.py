"""Course files served by the fake CMS and read by `read_file` and `view_page`
(T039, T040), with the worker's jobs run while the tools wait on a fake clock."""

import asyncio
from typing import TYPE_CHECKING

from fake_cms import FakeCms, Page
from sqlalchemy import Engine, delete
from tool_harness import HTML, fixture

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH
from giu_cms_mcp.store.access import file_access
from giu_cms_mcp.store.download import FileDownloader
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import job_handlers, run_one

if TYPE_CHECKING:
    # Only for its type, so the benchmarks can run on code before T101.
    from giu_cms_mcp.worker.ocr import OcrProcess

PDF_URL = "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130120000.pdf"
ZIP_URL = "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130123000.zip"
PPTX_URL = "/Uploads/70/2617/9000/GIU_2617_70_9000_20261123090000.pptx"
COURSE = {"course": 2617, "season": 70}


class FakeClock:
    """The time the file tools see. Each wait runs the next worker job, if any, so
    extraction happens while a tool waits, as with a real worker. OCR runs when no
    other job waits, or not at all without `ocr` (T149). With `ocr_process`, a file's
    OCR batches share one child, as in the worker (T101)."""

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        worker: bool = True,
        ocr_process: "OcrProcess | None" = None,
        ocr: bool = True,
    ) -> None:
        self.now = 0.0
        self.waits: list[float] = []
        self._handlers = (
            job_handlers(engine, store)
            if ocr_process is None
            else job_handlers(engine, store, ocr_process)
        )
        self._engine = engine
        self._worker = worker
        self._ocr = ocr

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        if self._worker:
            await asyncio.to_thread(self._run_next_job)
        self.now += seconds

    def _run_next_job(self) -> None:
        ran = run_one(self._engine, "worker-a", self._handlers, skip_kinds=["ocr"])
        if not ran and self._ocr:
            run_one(self._engine, "worker-a", self._handlers)


def run_remaining_jobs(engine: Engine, store: FileStore) -> None:
    """Run every queued job, as the worker does after `read_file` returned (for
    example a file's OCR batches, T101)."""
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def reader(engine: Engine, store: FileStore, clock: FakeClock) -> FileReader:
    return FileReader(
        FileDownloader(engine, store), engine, clock=clock.time, sleep=clock.sleep
    )


def serve(fake_cms: FakeCms, files: dict[str, bytes], swap: str | None = None) -> None:
    """Serve the course page fixture and `files` by URL. `swap` replaces item 5001's
    PDF link, to serve another kind of file in its place."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    body = fixture("normal", page="course_page")
    if swap is not None:
        body = body.replace(PDF_URL, swap)
    fake_cms.pages[COURSE_PAGE_PATH] = Page(body=body, headers=HTML)
    for url, data in files.items():
        fake_cms.pages[url] = Page(body=data)


def forget_seen_files(engine: Engine) -> None:
    """The next caller is another student: one who never saw a file link (D06)."""
    with engine.begin() as connection:
        connection.execute(delete(file_access))
