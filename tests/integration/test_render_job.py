"""The worker's `render` job and `request_render` on generated files, against the
Postgres named by DATABASE_URL."""

import hashlib
import json
import logging
import socket
import threading
import time
import zipfile
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from generated_files import (
    FakePage,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_zip,
    plain_image,
)
from sqlalchemy import Engine, event, insert, select, text, update

from giu_cms_mcp.render.pdf_page import MAX_LONG_SIDE, render_pdf_page
from giu_cms_mcp.render.pptx_slide import (
    CONVERSION_FAILED,
    CONVERSION_TIMEOUT,
    CONVERT_TIMEOUT_SECONDS,
    NO_IMAGES,
    ConversionError,
    ConversionInterrupted,
    ConversionTimeout,
    render_slide,
    render_slide_images,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.render import (
    CONVERT_LATER,
    CONVERT_LATER_AFTER,
    RenderRequest,
    request_render,
)
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker import render
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.render import (
    MAX_INTERRUPTIONS,
    TIMEOUT_ERROR,
    handle_render,
)

ORIGINAL = "originals/fake-lecture.pdf"
LECTURE = [FakePage("Fake page one"), FakePage("Fake page two", image=True)]
INNER_PDF = "Lab 5/fake manual (v2).pdf"
DECK = [
    FakeSlide(title="Fake slide one", image=True),
    FakeSlide(title="Fake slide two"),
    FakeSlide(title="Fake slide three"),
]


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


def extracted_file(
    engine: Engine, store: FileStore, data: bytes, ext: str = "pdf"
) -> int:
    """Keep `data` as an original and run its `extract` job, as T029 and T030 do."""
    store.write(ORIGINAL, data)
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"/Uploads/2617/70/1/fake-lecture.{ext}",
                ext=ext,
                size_bytes=len(data),
                sha256="0" * 64,
                original_path=ORIGINAL,
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(insert(jobs).values(kind="extract", file_id=file_id))
    run_next_job(engine, store)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM jobs"))
    return file_id


def run_next_job(engine: Engine, store: FileStore) -> None:
    assert run_one(engine, "worker-a", job_handlers(engine, store))


def image_paths(engine: Engine, file_id: int) -> dict[tuple[str, int], str | None]:
    with engine.connect() as connection:
        return {
            (row.inner_path, row.page_no): row.image_path
            for row in connection.execute(
                select(
                    file_pages.c.inner_path,
                    file_pages.c.page_no,
                    file_pages.c.image_path,
                ).where(file_pages.c.file_id == file_id)
            )
        }


def job_rows(engine: Engine) -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                select(
                    jobs.c.kind, jobs.c.status, jobs.c.payload, jobs.c.error
                ).order_by(jobs.c.id)
            )
        ]


def volume_files(store: FileStore) -> list[str]:
    return sorted(
        path.relative_to(store.root).as_posix()
        for path in store.root.rglob("*")
        if path.is_file()
    )


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Python-level network connections fail; the database driver (libpq) is not
    affected."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network connection attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.mark.usefixtures("no_network")
def test_requested_page_only_is_rendered_from_the_kept_original(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf(LECTURE)
    file_id = extracted_file(engine, store, data)

    assert request_render(engine, file_id, "", 2) == RenderRequest("queued")
    assert job_rows(engine) == [
        ("render", "queued", {"inner_path": "", "page_no": 2}, None)
    ]
    run_next_job(engine, store)

    path = f"pages/{file_id}/2.png"
    assert image_paths(engine, file_id) == {("", 1): None, ("", 2): path}
    assert volume_files(store) == [ORIGINAL, path]
    png = store.read(path)
    assert png == render_pdf_page(data, 2)
    pixmap = pymupdf.Pixmap(png)
    assert MAX_LONG_SIDE - 2 <= max(pixmap.width, pixmap.height) <= MAX_LONG_SIDE
    assert [row[:2] for row in job_rows(engine)] == [("render", "done")]
    with engine.connect() as connection:
        file = connection.execute(select(files).where(files.c.id == file_id)).one()
    assert (file.status, file.error) == ("ready", None)
    assert request_render(engine, file_id, "", 2) == RenderRequest("ready", path)


def test_pdf_page_inside_a_zip_is_rendered_from_the_kept_zip(
    engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(LECTURE)
    png = plain_image().tobytes("png")
    file_id = extracted_file(
        engine,
        store,
        make_zip([(INNER_PDF, pdf), ("plot.png", png)], zipfile.ZIP_STORED),
        ext="zip",
    )
    inner_image = f"inner/{hashlib.sha256(png).hexdigest()}.png"

    assert request_render(engine, file_id, INNER_PDF, 1) == RenderRequest("queued")
    run_next_job(engine, store)

    digest = hashlib.sha256(INNER_PDF.encode()).hexdigest()[:16]
    path = f"pages/{file_id}/{digest}-1.png"
    assert image_paths(engine, file_id) == {
        ("", 1): None,
        (INNER_PDF, 1): path,
        (INNER_PDF, 2): None,
        ("plot.png", 1): inner_image,
    }
    assert store.read(path) == render_pdf_page(pdf, 1)
    # Inner images already are their own page image.
    assert request_render(engine, file_id, "plot.png", 1) == RenderRequest(
        "ready", inner_image
    )


def test_page_that_already_has_an_image_is_left_alone(
    engine: Engine, store: FileStore
) -> None:
    file_id = extracted_file(engine, store, make_pdf(LECTURE))
    request_render(engine, file_id, "", 1)
    with engine.begin() as connection:
        connection.execute(
            update(file_pages)
            .where(file_pages.c.file_id == file_id, file_pages.c.page_no == 1)
            .values(image_path="pages/existing.png")
        )

    run_next_job(engine, store)

    assert image_paths(engine, file_id)[("", 1)] == "pages/existing.png"
    assert volume_files(store) == [ORIGINAL]
    assert [row[:2] for row in job_rows(engine)] == [("render", "done")]


def test_repeated_and_concurrent_requests_queue_one_job(
    engine: Engine, store: FileStore
) -> None:
    file_id = extracted_file(engine, store, make_pdf(LECTURE))
    start = threading.Barrier(8)
    results: list[RenderRequest] = []

    def widen_race(*args: object) -> None:
        # Hold every request between "no job yet" and its insert, so requests that
        # were not serialised would all queue a job.
        if "FROM jobs" in str(args[2]):
            time.sleep(0.1)

    def request() -> None:
        start.wait()
        results.append(request_render(engine, file_id, "", 1))

    event.listen(engine, "after_cursor_execute", widen_race)
    try:
        threads = [threading.Thread(target=request) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        event.remove(engine, "after_cursor_execute", widen_race)
    request_render(engine, file_id, "", 2)

    assert results == [RenderRequest("queued")] * 8
    assert [row[2] for row in job_rows(engine)] == [
        {"inner_path": "", "page_no": 1},
        {"inner_path": "", "page_no": 2},
    ]
    # Still one job for the page while it runs.
    with engine.begin() as connection:
        connection.execute(update(jobs).where(jobs.c.id == 1).values(status="running"))
    assert request_render(engine, file_id, "", 1) == RenderRequest("queued")
    assert len(job_rows(engine)) == 2


def test_pages_with_no_image_to_render_are_reported(
    engine: Engine, store: FileStore
) -> None:
    file_id = extracted_file(engine, store, make_docx(["Fake text"]), ext="docx")

    assert request_render(engine, file_id, "", 1) == RenderRequest("unsupported")
    assert request_render(engine, file_id, "", 2) == RenderRequest("not_found")
    assert job_rows(engine) == []


def test_render_past_the_time_limit_fails_the_job_only(
    engine: Engine, store: FileStore
) -> None:
    file_id = extracted_file(engine, store, make_pdf(LECTURE))
    request_render(engine, file_id, "", 1)
    # Far less than the time needed to start the child process.
    handlers = {"render": partial(handle_render, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    assert [(row[1], row[3]) for row in job_rows(engine)] == [("failed", TIMEOUT_ERROR)]
    assert image_paths(engine, file_id)[("", 1)] is None
    with engine.connect() as connection:
        status = connection.execute(
            select(files.c.status).where(files.c.id == file_id)
        ).scalar_one()
    assert status == "ready"
    # The failure is reported, not retried.
    assert request_render(engine, file_id, "", 1) == RenderRequest(
        "failed", error=TIMEOUT_ERROR
    )
    assert len(job_rows(engine)) == 1


def test_render_without_the_original_fails(engine: Engine, store: FileStore) -> None:
    file_id = extracted_file(engine, store, make_pdf(LECTURE))
    store.path(ORIGINAL).unlink()
    request_render(engine, file_id, "", 1)

    run_next_job(engine, store)

    assert [(row[1], row[3]) for row in job_rows(engine)] == [
        ("failed", "The original file is missing from the file store.")
    ]
    assert image_paths(engine, file_id)[("", 1)] is None


class FakeConverter:
    """Stands in for LibreOffice, which only the Docker image has (the real conversion
    is tested in tests/unit/test_render_pptx_slide.py). Returns one 4:3 page per
    slide, or raises `error`."""

    def __init__(self, error: ConversionError | None = None, delay: float = 0) -> None:
        self.error = error
        self.delay = delay
        self.calls: list[float] = []
        # Built once: each PDF MuPDF writes gets a new random document ID.
        self.pdf = make_pdf(
            [FakePage(f"Fake slide {n}", size=(720, 540)) for n in range(len(DECK))]
        )

    def __call__(self, deck: bytes, timeout: float, soffice: object) -> bytes:
        self.calls.append(timeout)
        time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.pdf


def use_converter(monkeypatch: pytest.MonkeyPatch, converter: FakeConverter) -> None:
    monkeypatch.setattr(render, "convert_pptx_to_pdf", converter)


def converted(deck: bytes, suffix: str) -> str:
    return f"converted/{hashlib.sha256(deck).hexdigest()}.{suffix}"


def test_pptx_slides_are_rendered_from_the_deck_converted_once(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = FakeConverter()
    use_converter(monkeypatch, converter)
    deck = make_pptx(DECK)
    file_id = extracted_file(engine, store, deck, ext="pptx")

    assert request_render(engine, file_id, "", 2) == RenderRequest("queued")
    run_next_job(engine, store)
    request_render(engine, file_id, "", 3)
    run_next_job(engine, store)

    first, second = f"pages/{file_id}/2.png", f"pages/{file_id}/3.png"
    assert image_paths(engine, file_id) == {
        ("", 1): None,
        ("", 2): first,
        ("", 3): second,
    }
    pdf = converter.pdf
    assert store.read(first) == render_slide(pdf, 2)
    assert pymupdf.Pixmap(store.read(first)).width == MAX_LONG_SIDE
    # Converted once, within the 2-minute limit per file; the PDF is kept.
    assert converter.calls == [CONVERT_TIMEOUT_SECONDS]
    assert store.read(converted(deck, "pdf")) == pdf
    assert [row[:2] for row in job_rows(engine)] == [("render", "done")] * 2
    assert request_render(engine, file_id, "", 2) == RenderRequest("ready", first)


def test_concurrent_slides_of_a_deck_convert_it_once(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = FakeConverter(delay=0.5)
    use_converter(monkeypatch, converter)
    file_id = extracted_file(engine, store, make_pptx(DECK), ext="pptx")
    for slide_no in (1, 2, 3):
        request_render(engine, file_id, "", slide_no)

    def work(worker: str) -> None:
        assert run_one(engine, worker, job_handlers(engine, store))

    threads = [threading.Thread(target=work, args=(f"worker-{n}",)) for n in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(converter.calls) == 1
    assert all(image_paths(engine, file_id).values())
    assert [row[:2] for row in job_rows(engine)] == [("render", "done")] * 3


def test_pptx_slide_inside_a_zip_is_rendered(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = FakeConverter()
    use_converter(monkeypatch, converter)
    inner_deck = "Week 3/fake slides.pptx"
    file_id = extracted_file(
        engine, store, make_zip([(inner_deck, make_pptx(DECK))]), ext="zip"
    )

    assert request_render(engine, file_id, inner_deck, 1) == RenderRequest("queued")
    run_next_job(engine, store)

    digest = hashlib.sha256(inner_deck.encode()).hexdigest()[:16]
    path = f"pages/{file_id}/{digest}-1.png"
    assert image_paths(engine, file_id)[(inner_deck, 1)] == path
    assert store.read(path) == render_slide(converter.pdf, 1)


def test_conversion_failure_falls_back_to_embedded_images(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = FakeConverter(ConversionError(CONVERSION_FAILED))
    use_converter(monkeypatch, converter)
    deck = make_pptx(DECK)
    file_id = extracted_file(engine, store, deck, ext="pptx")

    request_render(engine, file_id, "", 1)
    run_next_job(engine, store)
    request_render(engine, file_id, "", 2)
    run_next_job(engine, store)

    # Slide 1 has a picture: it is drawn instead.
    path = f"pages/{file_id}/1.png"
    assert image_paths(engine, file_id)[("", 1)] == path
    assert store.read(path) == render_slide_images(deck, 1)
    # Slide 2 has none: the job fails with both reasons.
    assert image_paths(engine, file_id)[("", 2)] is None
    assert [(row[1], row[3]) for row in job_rows(engine)] == [
        ("done", None),
        ("failed", f"{CONVERSION_FAILED} {NO_IMAGES}"),
    ]
    # The failure is kept, so the second slide did not convert again.
    assert len(converter.calls) == 1
    assert store.read(converted(deck, "error")).decode() == CONVERSION_FAILED
    assert request_render(engine, file_id, "", 2) == RenderRequest(
        "failed", error=f"{CONVERSION_FAILED} {NO_IMAGES}"
    )


def ten_minutes_later(engine: Engine, store: FileStore, deck: bytes) -> None:
    """As if the jobs and the interrupted conversion were 10 minutes older."""
    with engine.begin() as connection:
        connection.execute(
            update(jobs).values(locked_at=jobs.c.locked_at - CONVERT_LATER_AFTER)
        )
    times, last, error = json.loads(store.read(converted(deck, "retry")))
    earlier = [times, last - CONVERT_LATER_AFTER.total_seconds(), error]
    store.write(converted(deck, "retry"), json.dumps(earlier).encode())


@pytest.mark.parametrize(
    "interrupted",
    [ConversionTimeout(CONVERSION_TIMEOUT), ConversionInterrupted(CONVERSION_FAILED)],
    ids=["timeout", "killed"],
)
def test_an_interrupted_conversion_is_tried_again_later(
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    interrupted: ConversionInterrupted,
) -> None:
    converter = FakeConverter(interrupted)
    use_converter(monkeypatch, converter)
    deck = make_pptx(DECK)
    file_id = extracted_file(engine, store, deck, ext="pptx")
    request_render(engine, file_id, "", 1)

    with caplog.at_level(logging.WARNING, logger=render.__name__):
        run_next_job(engine, store)

    assert str(interrupted) in caplog.text
    later = RenderRequest("failed", error=CONVERT_LATER)
    assert request_render(engine, file_id, "", 1) == later
    # Another slide doesn't convert the deck again at once.
    request_render(engine, file_id, "", 2)
    run_next_job(engine, store)
    assert request_render(engine, file_id, "", 2) == later
    assert len(converter.calls) == 1

    converter.error = None
    ten_minutes_later(engine, store, deck)
    assert request_render(engine, file_id, "", 2) == RenderRequest("queued")
    run_next_job(engine, store)

    # The real slide, not the pictures on it.
    assert store.read(f"pages/{file_id}/2.png") == render_slide(converter.pdf, 2)
    with engine.connect() as connection:
        status = connection.execute(
            select(files.c.status).where(files.c.id == file_id)
        ).scalar_one()
    assert status == "ready"


def test_a_deck_whose_conversion_is_always_interrupted_is_given_up(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = FakeConverter(ConversionTimeout(CONVERSION_TIMEOUT))
    use_converter(monkeypatch, converter)
    deck = make_pptx(DECK)
    file_id = extracted_file(engine, store, deck, ext="pptx")

    for _ in range(MAX_INTERRUPTIONS):
        assert request_render(engine, file_id, "", 1) == RenderRequest("queued")
        run_next_job(engine, store)
        ten_minutes_later(engine, store, deck)

    # The slide's pictures instead, and no more conversions.
    assert store.read(f"pages/{file_id}/1.png") == render_slide_images(deck, 1)
    request_render(engine, file_id, "", 3)
    run_next_job(engine, store)
    assert request_render(engine, file_id, "", 3) == RenderRequest(
        "failed", error=f"{CONVERSION_TIMEOUT} {NO_IMAGES}"
    )
    assert len(converter.calls) == MAX_INTERRUPTIONS
