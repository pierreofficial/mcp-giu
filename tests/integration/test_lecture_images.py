"""The important pages the idle worker chooses and draws (T145), on generated files,
against the Postgres named by DATABASE_URL."""

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from generated_files import (
    FakeImage,
    FakePage,
    FakeSheet,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
    text_image_file,
)
from sqlalchemy import Engine, func, insert, select, text, update

from giu_cms_mcp.render.pdf_page import render_pdf_page
from giu_cms_mcp.render.pptx_slide import (
    CONVERSION_FAILED,
    ConversionError,
    ConversionInterrupted,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs, queue_job
from giu_cms_mcp.store.settings import LECTURE_IMAGES_PAUSED, write_flag
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker import render, visuals
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.reextract import Reextraction
from giu_cms_mcp.worker.visuals import MAX_ATTEMPTS, LectureImages

# A picture of text too small for OCR to read.
SMALL_PX = (290, 190)
FIGURE = FakePage("Fake figure", figure=1)
LECTURE = [FakePage("Fake intro"), FIGURE, FakePage("Fake end")]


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
def images(engine: Engine, store: FileStore) -> Iterator[LectureImages]:
    lecture_images = LectureImages(engine, store)
    yield lecture_images
    lecture_images.close()


def stored_file(engine: Engine, store: FileStore, data: bytes, ext: str) -> int:
    """A file with its text extracted, before the worker looked at its pages."""
    sha256 = hashlib.sha256(data).hexdigest()
    path = f"originals/{sha256}.{ext}"
    store.write(path, data)
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"/Uploads/2617/70/1/{sha256[:8]}.{ext}",
                ext=ext,
                size_bytes=len(data),
                sha256=sha256,
                original_path=path,
            )
            .returning(files.c.id)
        ).scalar_one()
        queue_job(connection, kind="extract", file_id=file_id, payload={"path": path})
    while run_one(engine, "worker-a", job_handlers(engine, store)):
        pass
    return file_id


def finish(images: LectureImages) -> None:
    while images.run_next():
        pass


def pages(engine: Engine, file_id: int) -> dict[tuple[str, int], tuple[Any, ...]]:
    """Each page's level and whether it has an image."""
    with engine.connect() as connection:
        rows = connection.execute(
            select(file_pages).where(file_pages.c.file_id == file_id)
        ).all()
    assert not any(row.visual_queued for row in rows)
    return {
        (row.inner_path, row.page_no): (row.visual, row.image_path is not None)
        for row in rows
    }


def set_pages(engine: Engine, file_id: int, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(
            update(file_pages).where(file_pages.c.file_id == file_id).values(**values)
        )


def attempts(engine: Engine, file_id: int) -> int:
    with engine.connect() as connection:
        found: int = connection.execute(
            select(files.c.visual_attempts).where(files.c.id == file_id)
        ).scalar_one()
    return found


def test_the_important_page_is_drawn_as_view_page_draws_it(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    data = make_pdf(LECTURE)
    file_id = stored_file(engine, store, data, "pdf")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("none", False),
        ("", 2): ("important", True),
        ("", 3): ("none", False),
    }
    assert store.read(f"pages/{file_id}/2.png") == render_pdf_page(data, 2)
    assert attempts(engine, file_id) == 0
    assert images.run_next() is False


def test_each_file_of_a_zip_is_looked_at(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    archive = make_zip(
        [
            ("lab/manual.pdf", make_pdf(LECTURE)),
            ("lab/notes.docx", make_docx(["Fake text", FakeImage(figure=2)])),
            ("marks.xlsx", make_xlsx([FakeSheet("Marks", [["Fake", 1]])])),
            ("photo.jpg", text_image_file("Fake specimen", "jpg")),
        ]
    )
    file_id = stored_file(engine, store, archive, "zip")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("none", False),
        ("lab/manual.pdf", 1): ("none", False),
        ("lab/manual.pdf", 2): ("important", True),
        ("lab/manual.pdf", 3): ("none", False),
        ("lab/notes.docx", 1): ("important", True),
        ("marks.xlsx", 1): ("none", False),
        ("photo.jpg", 1): ("important", True),
    }


def test_word_pictures_of_a_page_share_one_image(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    blocks = [FakeImage(figure=1), FakeImage(figure=2)]
    file_id = stored_file(engine, store, make_docx(blocks), "docx")

    finish(images)

    assert pages(engine, file_id) == {("", 1): ("important", True)}
    pixmap = pymupdf.Pixmap(store.read(f"pages/{file_id}/1.png"))
    # Both pictures are there, at about half of the size they are stored in.
    assert min(pixmap.width, pixmap.height) > 600


def test_a_deck_is_converted_only_for_slides_with_something_to_see(
    engine: Engine,
    store: FileStore,
    images: LectureImages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    converted: list[bytes] = []
    slide = (720.0, 540.0)

    def convert(deck: bytes, *args: Any, **options: Any) -> bytes:
        converted.append(deck)
        return make_pdf(
            [FakePage("Fake title", size=slide), FakePage("Fig", size=slide, figure=1)]
        )

    monkeypatch.setattr(render, "convert_pptx_to_pdf", convert)
    text_only = stored_file(engine, store, make_pptx([FakeSlide("Fake title")]), "pptx")
    finish(images)
    assert pages(engine, text_only) == {("", 1): ("none", False)}
    assert converted == []

    deck = make_pptx([FakeSlide("Fake title"), FakeSlide("Fig", picture="x")])
    file_id = stored_file(engine, store, deck, "pptx")
    finish(images)

    assert len(converted) == 1
    assert pages(engine, file_id) == {
        ("", 1): ("none", False),
        ("", 2): ("important", True),
    }


def test_a_small_picture_of_text_in_a_word_file_is_listed(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    pictures = [FakeImage("Fake lines of code", SMALL_PX)] * 6
    small = make_docx(["Fake text", *pictures])
    large = make_docx(["Fake text", FakeImage("Fake lines of code")])
    archive = make_zip([("s.docx", small), ("l.docx", large)])
    file_id = stored_file(engine, store, archive, "zip")

    finish(images)

    found = pages(engine, file_id)
    assert found["s.docx", 1] == ("maybe", False)
    assert found["l.docx", 1] == ("none", False)


def test_a_small_picture_of_text_on_a_slide_is_listed(
    engine: Engine,
    store: FileStore,
    images: LectureImages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # LibreOffice may make pictures smaller; OCR reads the deck's own.
    slide = FakePage(
        "Fake title",
        size=(720, 540),
        picture="Fake lines of code",
        picture_px=SMALL_PX,
        picture_rect=(36, 200, 252, 342),
    )
    monkeypatch.setattr(
        render, "convert_pptx_to_pdf", lambda *args, **options: make_pdf([slide] * 2)
    )
    code = "Fake lines of code"
    deck = make_pptx(
        [
            FakeSlide("Fake title", picture=code, picture_px=SMALL_PX),
            FakeSlide("Fake title", picture=code),
        ]
    )
    file_id = stored_file(engine, store, deck, "pptx")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("maybe", False),
        ("", 2): ("none", False),
    }


def test_a_deck_that_cannot_be_converted_keeps_the_hints_of_its_text(
    engine: Engine,
    store: FileStore,
    images: LectureImages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: Any, **options: Any) -> bytes:
        raise ConversionError(CONVERSION_FAILED)

    monkeypatch.setattr(render, "convert_pptx_to_pdf", fail)
    deck = make_pptx([FakeSlide("Fake title"), FakeSlide("Fig", picture="x")])
    file_id = stored_file(engine, store, deck, "pptx")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("none", False),
        ("", 2): ("maybe", False),
    }


def test_a_deck_whose_conversion_was_killed_is_looked_at_again(
    engine: Engine,
    store: FileStore,
    images: LectureImages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failures = [ConversionInterrupted(CONVERSION_FAILED)]

    def convert(*args: Any, **options: Any) -> bytes:
        if failures:
            raise failures.pop()
        return make_pdf([FakePage("Fake title"), FIGURE])

    monkeypatch.setattr(render, "convert_pptx_to_pdf", convert)
    deck = make_pptx([FakeSlide("Fake title"), FakeSlide("Fig", picture="x")])
    file_id = stored_file(engine, store, deck, "pptx")

    finish(images)
    finish(images)

    assert pages(engine, file_id)[("", 2)] == ("important", True)


def test_a_file_that_cannot_be_read_keeps_the_hints_of_its_text(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    with engine.connect() as connection:
        path = connection.execute(select(files.c.original_path)).scalar_one()
    store.write(path, b"not a PDF")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("none", False),
        ("", 2): ("maybe", False),
        ("", 3): ("none", False),
    }
    with engine.connect() as connection:
        status = connection.execute(select(files.c.status)).scalar_one()
    assert status == "ready"


def test_a_page_too_slow_to_draw_stays_important_without_an_image(
    engine: Engine, store: FileStore
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    set_pages(engine, file_id, visual="important", visual_queued=True)
    # Less than the child needs to start.
    images = LectureImages(engine, store, call_seconds=0)

    finish(images)

    assert set(pages(engine, file_id).values()) == {("important", False)}


def test_a_file_that_stops_the_worker_is_given_up(
    engine: Engine, store: FileStore
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    for attempt in range(1, MAX_ATTEMPTS + 1):
        killed = LectureImages(engine, store)
        killed.run_next()
        killed.close()
        assert attempts(engine, file_id) == attempt

    finish(LectureImages(engine, store))

    assert pages(engine, file_id)[("", 2)] == ("maybe", False)


def test_images_per_file_are_limited(
    engine: Engine,
    store: FileStore,
    images: LectureImages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(visuals, "MAX_FILE_IMAGES", 2)
    figures = [FakePage(f"Fake figure {n}", figure=n) for n in (1, 2, 3)]
    file_id = stored_file(engine, store, make_pdf(figures), "pdf")

    finish(images)

    assert pages(engine, file_id) == {
        ("", 1): ("important", True),
        ("", 2): ("important", True),
        ("", 3): ("important", False),
    }


def test_new_files_first_and_not_while_their_text_is_being_read(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    older = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    newer = stored_file(engine, store, make_pdf([FakePage("New"), FIGURE]), "pdf")
    with engine.begin() as connection:
        connection.execute(insert(jobs).values(kind="ocr", file_id=newer))

    finish(images)
    assert pages(engine, older)[("", 2)] == ("important", True)
    assert pages(engine, newer)[("", 2)] == (None, False)

    with engine.begin() as connection:
        connection.execute(update(jobs).values(status="done"))
    set_pages(engine, older, visual=None)
    while pages(engine, newer)[("", 1)] == (None, False):
        assert images.run_next()
    assert pages(engine, older)[("", 1)] == (None, False)


def test_nothing_is_chosen_or_drawn_while_switched_off(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    assert images.run_next()
    write_flag(engine, LECTURE_IMAGES_PAUSED, True)

    assert images.run_next() is False
    assert pages(engine, file_id)[("", 2)] == (None, False)

    write_flag(engine, LECTURE_IMAGES_PAUSED, False)
    finish(images)
    assert pages(engine, file_id)[("", 2)] == ("important", True)


def test_a_file_extracted_again_meanwhile_is_not_touched(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    assert images.run_next()
    with engine.begin() as connection:
        connection.execute(
            update(files).values(status="processing", extracted_at=func.now())
        )

    finish(images)

    assert pages(engine, file_id)[("", 2)] == (None, False)


def test_a_file_stored_before_is_looked_at_after_its_text_is_read_again(
    engine: Engine, store: FileStore, images: LectureImages
) -> None:
    file_id = stored_file(engine, store, make_pdf(LECTURE), "pdf")
    with engine.begin() as connection:
        connection.execute(update(files).values(extraction_version=0))
    assert images.run_next() is False

    assert Reextraction(engine, store).run_next()
    # The renewed OCR text comes first: its jobs are over here.
    with engine.begin() as connection:
        connection.execute(update(jobs).values(status="done"))
    finish(images)

    assert pages(engine, file_id)[("", 2)] == ("important", True)
