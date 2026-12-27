"""The worker's render lane, its wake-up and the images that come before OCR (T149),
against the Postgres named by DATABASE_URL."""

import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from generated_files import FakePage, make_pdf
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.config import JobLease
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job, claim_page_jobs, jobs, queue_job
from giu_cms_mcp.store.render import request_renders
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.background import background, child_ids
from giu_cms_mcp.worker.listen import JobListener
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.ocr import OcrProcess
from giu_cms_mcp.worker.page_lane import PageLane
from giu_cms_mcp.worker.render import PageDrawer
from giu_cms_mcp.worker.visual_child import PageChild
from giu_cms_mcp.worker.visuals import FirstImages

FIVE_PAGES = [FakePage(f"Fake page {n}") for n in range(1, 6)]


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path)


@pytest.fixture
def lane(engine: Engine, store: FileStore) -> Iterator[PageLane]:
    # Nothing is found by polling: a test that forgets to wake it fails.
    lane = PageLane(
        engine,
        "worker-a",
        PageDrawer(engine, store),
        JobLease(),
        poll_seconds=60,
    )
    lane.start()
    yield lane
    lane.close()


def queued_file(engine: Engine, store: FileStore, pages: list[FakePage]) -> int:
    """A file a student just opened, with its `extract` job queued."""
    data = make_pdf(pages)
    with engine.begin() as connection:
        count = connection.execute(text("SELECT count(*) FROM files")).scalar_one()
        path = f"originals/fake-{count}.pdf"
        store.write(path, data)
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"/Uploads/2617/70/1/fake-{count}.pdf",
                ext="pdf",
                size_bytes=len(data),
                sha256=f"{count:064}",
                original_path=path,
            )
            .returning(files.c.id)
        ).scalar_one()
        queue_job(connection, kind="extract", file_id=file_id, payload={})
    return file_id


def extracted(engine: Engine, store: FileStore, pages: list[FakePage]) -> int:
    file_id = queued_file(engine, store, pages)
    assert run_one(engine, "worker-a", job_handlers(engine, store))
    return file_id


def drawn(engine: Engine, file_id: int) -> list[int]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(file_pages.c.page_no)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.image_path.is_not(None),
                )
                .order_by(file_pages.c.page_no)
            ).scalars()
        )


def wait_for(done: Callable[[], bool], seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "It took too long."
        time.sleep(0.05)


def statuses(engine: Engine, kind: str) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(jobs.c.status).where(jobs.c.kind == kind).order_by(jobs.c.id)
            ).scalars()
        )


def test_the_waiting_pages_of_one_document_are_claimed_together(
    engine: Engine, store: FileStore
) -> None:
    one, other = (extracted(engine, store, FIVE_PAGES) for _ in range(2))
    request_renders(engine, one, "", [2, 1])
    request_renders(engine, other, "", [1])
    request_renders(engine, one, "", [2, 4])

    batches = [claim_page_jobs(engine, "worker-a") for _ in range(3)]

    assert [
        [(job.file_id, job.payload["page_no"]) for job in batch] for batch in batches
    ] == [[(one, 2), (one, 1), (one, 4)], [(other, 1)], []]


def test_the_lane_draws_a_document_s_pages_in_one_child(
    engine: Engine, store: FileStore, lane: PageLane, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[PageChild] = []
    start = PageChild.start

    def counted(child: PageChild) -> Any:
        if child not in started:
            started.append(child)
        return start(child)

    monkeypatch.setattr(PageChild, "start", counted)
    file_id = extracted(engine, store, FIVE_PAGES)

    request_renders(engine, file_id, "", [1, 2, 3])
    lane.wake()
    wait_for(lambda: statuses(engine, "render") == ["done"] * 3)
    # The next pages come from the same child.
    request_renders(engine, file_id, "", [5])
    lane.wake()
    wait_for(lambda: statuses(engine, "render") == ["done"] * 4)

    assert drawn(engine, file_id) == [1, 2, 3, 5]
    assert len(started) == 1


def test_a_page_the_lane_cannot_draw_fails_alone(
    engine: Engine, store: FileStore, lane: PageLane
) -> None:
    file_id = extracted(engine, store, FIVE_PAGES)
    request_renders(engine, file_id, "", [1, 2])
    with engine.begin() as connection:
        queue_job(connection, kind="render", file_id=file_id, payload={})
    lane.wake()

    wait_for(lambda: statuses(engine, "render") == ["done", "done", "failed"])
    assert drawn(engine, file_id) == [1, 2]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows can't pause a process")
def test_a_background_child_stands_still_while_a_page_is_drawn() -> None:
    child = PageChild(call_seconds=5)
    try:
        [process_id] = child_ids(child.start())

        def state() -> str:
            stat = Path(f"/proc/{process_id}/stat").read_text()
            return stat.rpartition(")")[2].split()[0]

        with background.paused():
            wait_for(lambda: state() == "T")
            before = background.running_time()
            time.sleep(0.05)
            assert background.running_time() == before
        wait_for(lambda: state() != "T")
    finally:
        child.close()


def test_a_queued_job_wakes_the_listener(engine: Engine, store: FileStore) -> None:
    kinds: list[str] = []
    heard = threading.Event()

    def on_job(kind: str) -> None:
        kinds.append(kind)
        heard.set()

    file_id = extracted(engine, store, FIVE_PAGES)
    listener = JobListener(engine, on_job)
    listener.start()
    try:
        for _ in range(100):
            with engine.begin() as connection:
                queue_job(connection, kind="render", file_id=file_id, payload={})
            # It may not be listening yet for the first ones.
            if heard.wait(0.1):
                break
    finally:
        listener.close()
    assert set(kinds) == {"render"}


def test_first_images_come_before_the_scanned_pages_are_read(
    engine: Engine, store: FileStore
) -> None:
    file_id = queued_file(
        engine, store, [FakePage("Fake page", figure=1), FakePage("Scan", scanned=True)]
    )
    first_images = FirstImages(engine, store)
    drawn_at_ocr: list[list[int]] = []

    def between(job: Job) -> None:
        while first_images.run_next():
            pass
        drawn_at_ocr.append(drawn(engine, file_id))

    process = OcrProcess()
    handlers = job_handlers(engine, store, process, between)
    try:
        while run_one(engine, "worker-a", handlers):
            pass
    finally:
        process.close()
        first_images.close()

    assert statuses(engine, "ocr") == ["done"]
    # Before the OCR of its first page.
    assert 1 in drawn_at_ocr[0]


def test_a_file_opened_during_ocr_is_extracted_before_the_next_page(
    engine: Engine, store: FileStore
) -> None:
    scan = queued_file(
        engine, store, [FakePage(f"Scan {n}", scanned=True) for n in "ab"]
    )
    order: list[str] = []
    opened: list[int] = []

    def between(job: Job) -> None:
        if not opened:
            opened.append(queued_file(engine, store, FIVE_PAGES))
        while run_one(engine, "worker-a", handlers, max_priority=0, skip_file=scan):
            order.append("extract")
        order.append("ocr page")

    handlers = job_handlers(engine, store, None, between)
    while run_one(engine, "worker-a", handlers):
        pass

    assert order == ["extract", "ocr page", "ocr page"]
    assert statuses(engine, "ocr") == ["done"]
