"""The worker's `extract` and `ocr` jobs on generated files, against the Postgres named
by DATABASE_URL."""

import hashlib
import zipfile
from collections.abc import Iterator
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from generated_files import (
    FakeHeading,
    FakeImage,
    FakePage,
    FakeSheet,
    FakeSlide,
    FakeTable,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    plain_image,
)
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.extract.zip import format_size, read_member
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.ocr import TIMEOUT_ERROR, handle_ocr

ORIGINAL = "originals/fake-lecture.pdf"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE jobs, file_pages, files RESTART IDENTITY"))
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path)


def queue_extract(
    engine: Engine, store: FileStore, data: bytes | None, ext: str = "pdf"
) -> int:
    """Store `data` as a kept original (none if `None`) and queue its `extract` job."""
    if data is not None:
        store.write(ORIGINAL, data)
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url="/Uploads/2617/70/1/fake-lecture.pdf",
                ext=ext,
                size_bytes=0 if data is None else len(data),
                sha256="0" * 64,
                original_path=ORIGINAL,
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(jobs).values(
                kind="extract", file_id=file_id, payload={"path": ORIGINAL}
            )
        )
    return file_id


def run_next_job(engine: Engine, store: FileStore) -> None:
    assert run_one(engine, "worker-a", job_handlers(engine, store))


def file_row(engine: Engine, file_id: int) -> Any:
    with engine.connect() as connection:
        return connection.execute(select(files).where(files.c.id == file_id)).one()


def page_rows(engine: Engine, file_id: int) -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                select(
                    file_pages.c.inner_path,
                    file_pages.c.page_no,
                    file_pages.c.text,
                    file_pages.c.ocr,
                    file_pages.c.has_images,
                    file_pages.c.image_path,
                )
                .where(file_pages.c.file_id == file_id)
                .order_by(file_pages.c.inner_path, file_pages.c.page_no)
            )
        ]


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


def test_text_pdf_yields_one_page_row_per_page(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf([FakePage("Fake lecture one"), FakePage("Fake lecture two")])
    file_id = queue_extract(engine, store, data)

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, "Fake lecture one", False, False, None),
        ("", 2, "Fake lecture two", False, False, None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 2, None)
    assert file.extracted_at is not None
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]
    # The original is kept for on-demand rendering (D12).
    assert store.read(ORIGINAL) == data


def test_pages_with_images_are_flagged(engine: Engine, store: FileStore) -> None:
    data = make_pdf([FakePage("Text only"), FakePage("Diagram below", image=True)])
    file_id = queue_extract(engine, store, data)

    run_next_job(engine, store)

    assert [row[4] for row in page_rows(engine, file_id)] == [False, True]


def test_page_with_no_text_layer_queues_an_ocr_job(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf(
        [
            FakePage("Typed page"),
            FakePage("Fake scan one", scanned=True),
            FakePage("Typed again", image=True),
            FakePage("Fake scan two", scanned=True),
        ]
    )
    file_id = queue_extract(engine, store, data)

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, "Typed page", False, False, None),
        ("", 2, "", False, True, None),
        ("", 3, "Typed again", False, True, None),
        ("", 4, "", False, True, None),
    ]
    assert job_rows(engine) == [
        ("extract", "done", {"path": ORIGINAL}, None),
        (
            "ocr",
            "queued",
            {
                "pages": [
                    {"inner_path": "", "page_no": 2},
                    {"inner_path": "", "page_no": 4},
                ]
            },
            None,
        ),
    ]
    with engine.connect() as connection:
        assert connection.execute(select(jobs.c.file_id)).scalars().all() == [
            file_id,
            file_id,
        ]
    # The file is ready only once OCR has filled in the scanned pages (T031).
    file = file_row(engine, file_id)
    assert (file.status, file.page_count) == ("processing", 4)


def test_extracting_again_replaces_the_pages(engine: Engine, store: FileStore) -> None:
    file_id = queue_extract(engine, store, make_pdf([FakePage("Old"), FakePage("Old")]))
    run_next_job(engine, store)
    store.write(ORIGINAL, make_pdf([FakePage("New")]))
    with engine.begin() as connection:
        connection.execute(insert(jobs).values(kind="extract", file_id=file_id))

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [("", 1, "New", False, False, None)]
    assert file_row(engine, file_id).page_count == 1


def test_pptx_yields_one_page_row_per_slide(engine: Engine, store: FileStore) -> None:
    data = make_pptx(
        [
            FakeSlide(title="Fake slides", texts=["Point"], notes="Fake note"),
            FakeSlide(title="Diagram", image=True),
        ]
    )
    file_id = queue_extract(engine, store, data, ext="pptx")

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        (
            "",
            1,
            "Fake slides\n\nPoint\n\n[Speaker notes]\nFake note",
            False,
            False,
            None,
        ),
        ("", 2, "Diagram", False, True, None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 2, None)
    # Slides never need OCR (D07).
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]


def test_docx_yields_its_text_in_order_and_flags_pictures(
    engine: Engine, store: FileStore
) -> None:
    data = make_docx(
        [
            FakeHeading("Fake lab"),
            "Do this.",
            FakeTable([["A", "B"], ["1", "2"]]),
            FakeImage(),
        ]
    )
    file_id = queue_extract(engine, store, data, ext="docx")

    run_next_job(engine, store)

    text = "# Fake lab\n\nDo this.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |"
    assert page_rows(engine, file_id) == [("", 1, text, False, True, None)]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]


def test_xlsx_yields_one_page_row_per_sheet(engine: Engine, store: FileStore) -> None:
    data = make_xlsx(
        [
            FakeSheet("Slots", [["Group", "Slot"], ["T-1", "09:00"]]),
            FakeSheet("Grades", [["Name", "Quiz"], ["Fake Student", 7]]),
        ]
    )
    file_id = queue_extract(engine, store, data, ext="xlsx")

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        (
            "",
            1,
            "# Sheet: Slots\n\n| Group | Slot |\n| --- | --- |\n| T-1 | 09:00 |",
            False,
            False,
            None,
        ),
        (
            "",
            2,
            "# Sheet: Grades\n\n| Name | Quiz |\n| --- | --- |\n| Fake Student | 7 |",
            False,
            False,
            None,
        ),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 2, None)
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]


def test_text_file_yields_its_content_as_is(engine: Engine, store: FileStore) -> None:
    code = 'def main():\n    print("Fake lab")\n'
    file_id = queue_extract(engine, store, code.encode(), ext="py")

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, 'def main():\n    print("Fake lab")', False, False, None)
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]


def test_text_file_in_an_unknown_encoding_is_read(
    engine: Engine, store: FileStore
) -> None:
    # Windows-1252 with a byte that is undefined there too; not valid UTF-8.
    data = "Fake “notes” café".encode("cp1252") + b"\x81"
    file_id = queue_extract(engine, store, data, ext="csv")

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, "Fake “notes” café\ufffd", False, False, None)
    ]
    assert file_row(engine, file_id).status == "ready"


@pytest.mark.parametrize("ext", ["png", "jpg"])
def test_image_file_page_points_at_the_kept_original(
    engine: Engine, store: FileStore, ext: str
) -> None:
    data = plain_image().tobytes(ext)
    file_id = queue_extract(engine, store, data, ext=ext)

    run_next_job(engine, store)

    # `view_page` (T040) returns the page's image, which is the file itself.
    assert page_rows(engine, file_id) == [("", 1, "", False, True, ORIGINAL)]
    assert store.read(ORIGINAL) == data
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    # Images have no text and are not OCR'd (D07).
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]


@pytest.mark.parametrize(
    ("data", "ext", "error"),
    [
        (b"not a pdf", "pdf", "The file is not a readable PDF."),
        (
            make_pdf([FakePage("Secret")], password="fake-password"),
            "pdf",
            "The PDF is password-protected.",
        ),
        (b"not a docx", "docx", "The file is not a readable Word file."),
        (b"not an xlsx", "xlsx", "The file is not a readable Excel file."),
        (
            bytes(range(256)),
            "txt",
            "The file is not a readable text file: it looks like binary data.",
        ),
        (b"not a png", "png", "The file is not a readable PNG or JPG image."),
        (b"not a zip", "zip", "The file is not a readable ZIP archive."),
        (b"fake", "fake-ext", "This file type is not supported."),
        (None, "pdf", "The original file is missing from the file store."),
    ],
)
def test_failed_extraction_marks_the_job_and_the_file_failed(
    engine: Engine, store: FileStore, data: bytes | None, ext: str, error: str
) -> None:
    file_id = queue_extract(engine, store, data, ext)

    run_next_job(engine, store)

    assert job_rows(engine) == [("extract", "failed", {"path": ORIGINAL}, error)]
    file = file_row(engine, file_id)
    assert (file.status, file.error, file.page_count) == ("failed", error, None)
    assert page_rows(engine, file_id) == []


SCANNED_PDF = [
    FakePage("Typed page"),
    FakePage("Fake scanned exam question one", scanned=True),
    FakePage("Second fake page: x = 42", scanned=True),
]


def test_ocr_job_fills_in_the_scanned_pages(engine: Engine, store: FileStore) -> None:
    data = make_pdf(SCANNED_PDF)
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, "Typed page", False, False, None),
        ("", 2, "Fake scanned exam question one", True, True, None),
        ("", 3, "Second fake page: x = 42", True, True, None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 3, None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]
    assert store.read(ORIGINAL) == data


def test_ocr_past_the_time_limit_is_stopped(engine: Engine, store: FileStore) -> None:
    file_id = queue_extract(engine, store, make_pdf(SCANNED_PDF))
    run_next_job(engine, store)
    # Far less than the time needed to start the child process and load the models.
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    assert [(row[0], row[1], row[3]) for row in job_rows(engine)] == [
        ("extract", "done", None),
        ("ocr", "failed", TIMEOUT_ERROR),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("failed", TIMEOUT_ERROR)
    assert [row[2:4] for row in page_rows(engine, file_id)] == [
        ("Typed page", False),
        ("", False),
        ("", False),
    ]


def test_ocr_without_the_original_fails(engine: Engine, store: FileStore) -> None:
    file_id = queue_extract(engine, store, make_pdf(SCANNED_PDF))
    run_next_job(engine, store)
    store.path(ORIGINAL).unlink()

    run_next_job(engine, store)

    error = "The original file is missing from the file store."
    assert [(row[0], row[1], row[3]) for row in job_rows(engine)] == [
        ("extract", "done", None),
        ("ocr", "failed", error),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("failed", error)


def make_zip(
    entries: list[tuple[str, bytes]], compression: int = zipfile.ZIP_DEFLATED
) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def test_zip_yields_a_listing_and_each_inner_file_by_its_inner_path(
    engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf([FakePage("Fake lecture one"), FakePage("Fake lecture two")])
    docx = make_docx([FakeHeading("Fake lab"), "Do this."])
    png = plain_image().tobytes("png")
    data = make_zip(
        [
            ("lab5/manual.pdf", pdf),
            ("lab5/spec.docx", docx),
            ("lab5/notes.txt", b"Fake notes"),
            ("lab5/plot.png", png),
            ("../../escape.txt", b"Fake escape"),
        ]
    )
    file_id = queue_extract(engine, store, data, ext="zip")

    run_next_job(engine, store)

    listing = (
        "# ZIP listing: 5 files\n\n"
        "| Path | Size | Pages | Status |\n| --- | --- | --- | --- |\n"
        f"| lab5/manual.pdf | {len(pdf) / 1024:.1f} KB | 2 | read |\n"
        f"| lab5/spec.docx | {len(docx) / 1024:.1f} KB | 1 | read |\n"
        "| lab5/notes.txt | 10 B | 1 | read |\n"
        f"| lab5/plot.png | {format_size(len(png))} | 1 | read |\n"
        "| ../../escape.txt | 11 B |  | not read: unsafe path |"
    )
    image_path = f"inner/{hashlib.sha256(png).hexdigest()}.png"
    assert page_rows(engine, file_id) == [
        ("", 1, listing, False, False, None),
        ("lab5/manual.pdf", 1, "Fake lecture one", False, False, None),
        ("lab5/manual.pdf", 2, "Fake lecture two", False, False, None),
        ("lab5/notes.txt", 1, "Fake notes", False, False, None),
        ("lab5/plot.png", 1, "", False, True, image_path),
        ("lab5/spec.docx", 1, "# Fake lab\n\nDo this.", False, False, None),
    ]
    assert store.read(image_path) == png
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]
    # Nothing is unpacked next to the original; inner files are read from it.
    assert store.read(ORIGINAL) == data
    assert read_member(store.read(ORIGINAL), "lab5/spec.docx") == docx


def test_ocr_job_fills_in_the_scanned_pages_of_a_pdf_inside_a_zip(
    engine: Engine, store: FileStore
) -> None:
    # Stored: the generated scans are raw pixels, which compress too well to be read.
    data = make_zip(
        [("exams/scan.pdf", make_pdf(SCANNED_PDF)), ("notes.txt", b"Fake notes")],
        zipfile.ZIP_STORED,
    )
    file_id = queue_extract(engine, store, data, ext="zip")
    run_next_job(engine, store)
    assert job_rows(engine)[1][:3] == (
        "ocr",
        "queued",
        {
            "pages": [
                {"inner_path": "exams/scan.pdf", "page_no": 2},
                {"inner_path": "exams/scan.pdf", "page_no": 3},
            ]
        },
    )
    assert file_row(engine, file_id).status == "processing"

    run_next_job(engine, store)

    assert [row[:4] for row in page_rows(engine, file_id)[1:]] == [
        ("exams/scan.pdf", 1, "Typed page", False),
        ("exams/scan.pdf", 2, "Fake scanned exam question one", True),
        ("exams/scan.pdf", 3, "Second fake page: x = 42", True),
        ("notes.txt", 1, "Fake notes", False),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]


def test_ocr_of_a_missing_inner_file_fails(engine: Engine, store: FileStore) -> None:
    data = make_zip([("exams/scan.pdf", make_pdf(SCANNED_PDF))], zipfile.ZIP_STORED)
    file_id = queue_extract(engine, store, data, ext="zip")
    run_next_job(engine, store)
    store.write(ORIGINAL, make_zip([("other.txt", b"Fake")]))

    run_next_job(engine, store)

    error = "The file is not in the ZIP or can't be read from it."
    assert [(row[0], row[1], row[3]) for row in job_rows(engine)] == [
        ("extract", "done", None),
        ("ocr", "failed", error),
    ]
    assert file_row(engine, file_id).error == error
