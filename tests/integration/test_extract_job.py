"""The worker's `extract` and `ocr` jobs on generated files, against the Postgres named
by DATABASE_URL."""

import hashlib
import zipfile
from collections.abc import Callable, Iterator, Mapping
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import pytest
from generated_files import (
    ICON_RECT,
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
    make_zip,
    plain_image,
    text_image_file,
    text_picture,
)
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.extract.embedded import LIMIT_REACHED
from giu_cms_mcp.extract.pptx import extract_pptx
from giu_cms_mcp.extract.zip import format_size, read_member
from giu_cms_mcp.store.files import PAGE_NOT_READ, file_pages, files
from giu_cms_mcp.store.jobs import claim_job, jobs, queue_job
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.extract import SUPERSEDED_ERROR
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.ocr import (
    OCR_TIMEOUT_SECONDS,
    OcrProcess,
    OcrTimeout,
    handle_ocr,
    ocr_document_pages,
    open_documents,
)

ORIGINAL = "originals/fake-lecture.pdf"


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
                ],
                "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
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
    assert (file.status, file.page_count, file.error) == ("processing", 1, None)
    # The whole image is read by OCR like a large embedded image (T074).
    assert job_rows(engine)[1][:3] == (
        "ocr",
        "queued",
        {
            "images": [{"inner_path": "", "page_no": 1, "count": 1}],
            "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
        },
    )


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


def test_ocr_past_the_time_limit_is_stopped_and_the_typed_pages_are_kept(
    engine: Engine, store: FileStore
) -> None:
    file_id = queue_extract(engine, store, make_pdf(SCANNED_PDF))
    run_next_job(engine, store)
    # Far less than the time needed to start the child process and load the models.
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    assert [(row[0], row[1], row[3]) for row in job_rows(engine)] == [
        ("extract", "done", None),
        ("ocr", "done", None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    # No fingerprint: a file read in part must not hide another as its duplicate.
    assert file.text_sha256 is None
    assert [row[2:4] for row in page_rows(engine, file_id)] == [
        ("Typed page", False),
        (PAGE_NOT_READ, False),
        (PAGE_NOT_READ, False),
    ]


def test_ocr_keeps_the_pages_read_before_the_time_limit(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = queue_extract(engine, store, make_pdf(SCANNED_PDF))
    run_next_job(engine, store)
    calls: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", in_process_child(1, calls))

    run_next_job(engine, store)

    assert calls == [("ocr_document_pages", ("", [2]))]
    assert [row[2:4] for row in page_rows(engine, file_id)] == [
        ("Typed page", False),
        ("Fake scanned exam question one", True),
        (PAGE_NOT_READ, False),
    ]
    assert file_row(engine, file_id).status == "ready"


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
    assert (file.status, file.page_count, file.error) == ("processing", 1, None)
    # The inner image is OCR'd like an image file.
    assert job_rows(engine) == [
        ("extract", "done", {"path": ORIGINAL}, None),
        (
            "ocr",
            "queued",
            {
                "images": [{"inner_path": "lab5/plot.png", "page_no": 1, "count": 1}],
                "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
            },
            None,
        ),
    ]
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
            ],
            "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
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


# Text drawn inside large pictures (T074).
PICTURE_TEXT = "Quarterly lab marks"
OTHER_PICTURE_TEXT = "Midterm grade table"


def test_large_pdf_image_text_is_added_at_the_end_of_its_page(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf(
        [
            FakePage("Fake lecture one", picture=PICTURE_TEXT),
            FakePage("Fake lecture two", image=True),
        ]
    )
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)
    assert job_rows(engine)[1][:3] == (
        "ocr",
        "queued",
        {
            "images": [{"inner_path": "", "page_no": 1, "count": 1}],
            "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
        },
    )
    assert file_row(engine, file_id).status == "processing"

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        (
            "",
            1,
            f"Fake lecture one\n\n[Image text, page 1]\n{PICTURE_TEXT}",
            False,
            True,
            None,
        ),
        ("", 2, "Fake lecture two", False, True, None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 2, None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]


def test_large_slide_picture_text_is_added_at_the_end_of_its_slide(
    engine: Engine, store: FileStore
) -> None:
    data = make_pptx(
        [
            FakeSlide("Fake lab", picture=PICTURE_TEXT),
            FakeSlide("Small picture", image=True),
            # The same picture again: read once, shown on both slides.
            FakeSlide("Fake lab again", picture=PICTURE_TEXT),
        ]
    )
    slide_texts = [page.text for page in extract_pptx(data)]
    file_id = queue_extract(engine, store, data, ext="pptx")
    run_next_job(engine, store)

    run_next_job(engine, store)

    assert [row[1:4] for row in page_rows(engine, file_id)] == [
        (1, f"{slide_texts[0]}\n\n[Image text, slide 1]\n{PICTURE_TEXT}", False),
        (2, slide_texts[1], False),
        (3, f"{slide_texts[2]}\n\n[Image text, slide 3]\n{PICTURE_TEXT}", False),
    ]
    assert file_row(engine, file_id).status == "ready"


def test_large_word_picture_text_is_placed_where_the_picture_is(
    engine: Engine, store: FileStore
) -> None:
    data = make_docx(
        [
            FakeHeading("Fake lab"),
            "Before the picture",
            FakeImage(PICTURE_TEXT),
            "After the picture",
            FakeImage(),
        ]
    )
    file_id = queue_extract(engine, store, data, ext="docx")
    run_next_job(engine, store)
    assert page_rows(engine, file_id)[0][2] == (
        "# Fake lab\n\nBefore the picture\n\nAfter the picture"
    )

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        (
            "",
            1,
            (
                "# Fake lab\n\nBefore the picture\n\n"
                f"[Image text]\n{PICTURE_TEXT}\n\nAfter the picture"
            ),
            False,
            True,
            None,
        )
    ]
    assert file_row(engine, file_id).status == "ready"


@pytest.mark.parametrize(
    ("data", "ext"),
    [
        (make_pdf([FakePage("Fake lecture", image=True)]), "pdf"),
        (
            make_pdf(
                [
                    FakePage(
                        "Fake lecture",
                        picture=PICTURE_TEXT,
                        picture_px=(240, 160),
                        picture_rect=ICON_RECT,
                    )
                ]
            ),
            "pdf",
        ),
        (make_pptx([FakeSlide("Fake lab", image=True)]), "pptx"),
        (
            make_pptx(
                [
                    FakeSlide(
                        "Fake lab",
                        picture=PICTURE_TEXT,
                        picture_px=(240, 160),
                        picture_inches=(0.6, 0.4),
                    )
                ]
            ),
            "pptx",
        ),
        (make_docx(["Fake lab", FakeImage()]), "docx"),
        (
            make_docx(["Fake lab", FakeImage(PICTURE_TEXT, px=(240, 160), inches=0.6)]),
            "docx",
        ),
    ],
)
def test_icons_are_not_ocrd(
    engine: Engine, store: FileStore, data: bytes, ext: str
) -> None:
    file_id = queue_extract(engine, store, data, ext=ext)

    run_next_job(engine, store)

    assert job_rows(engine) == [("extract", "done", {"path": ORIGINAL}, None)]
    assert file_row(engine, file_id).status == "ready"
    assert "[Image text" not in page_rows(engine, file_id)[0][2]


def test_image_text_is_found_by_full_text_search(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf(
        [
            FakePage("Fake lecture one"),
            FakePage("Fake lecture two", picture=PICTURE_TEXT),
        ]
    )
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)
    run_next_job(engine, store)

    with engine.connect() as connection:
        found = connection.execute(
            text(
                "SELECT page_no FROM file_pages WHERE file_id = :file_id"
                " AND to_tsvector('simple', text) @@ plainto_tsquery('simple', :query)"
            ),
            {"file_id": file_id, "query": "quarterly marks"},
        ).scalars()
        assert list(found) == [2]


def in_process_child(
    calls_allowed: int, calls: list[tuple[str, tuple[Any, ...]]]
) -> type:
    """An `OcrChild` that runs in the test process and reaches the time limit after
    `calls_allowed` calls, which it records in `calls`."""

    class InProcessChild:
        def __init__(
            self, documents: Mapping[str, tuple[str, bytes]], timeout: float
        ) -> None:
            self.documents = documents
            self.timeout = timeout
            self.seconds_used = 0.0

        def __enter__(self) -> Self:
            open_documents(self.documents)
            return self

        def __exit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            traceback: TracebackType | None,
        ) -> None:
            pass

        def call(self, function: Callable[..., Any], *args: Any) -> Any:
            if len(calls) == calls_allowed:
                raise OcrTimeout
            calls.append((function.__name__, args))
            return function(*args)

    return InProcessChild


def test_ocr_limit_reads_scanned_pages_first_then_images_in_page_order(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = make_pdf(
        [
            FakePage("Typed page one", picture=PICTURE_TEXT),
            FakePage("Fake scanned exam question one", scanned=True),
            FakePage("Typed page three", picture=OTHER_PICTURE_TEXT),
            FakePage(
                "Typed page four", picture=OTHER_PICTURE_TEXT, picture_px=(700, 400)
            ),
        ]
    )
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)
    assert job_rows(engine)[1][2] == {
        "pages": [{"inner_path": "", "page_no": 2}],
        "images": [
            {"inner_path": "", "page_no": 1, "count": 1},
            {"inner_path": "", "page_no": 3, "count": 1},
            {"inner_path": "", "page_no": 4, "count": 1},
        ],
        "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
    }
    calls: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", in_process_child(2, calls))

    run_next_job(engine, store)

    assert calls == [
        ("ocr_document_pages", ("", [2])),
        ("ocr_embedded_picture", ("", 1, 0)),
    ]
    skipped = f"[Image text, page {{}}: 1 image not read, {LIMIT_REACHED}]"
    assert [row[1:4] for row in page_rows(engine, file_id)] == [
        (1, f"Typed page one\n\n[Image text, page 1]\n{PICTURE_TEXT}", False),
        (2, "Fake scanned exam question one", True),
        (3, f"Typed page three\n\n{skipped.format(3)}", False),
        (4, f"Typed page four\n\n{skipped.format(4)}", False),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]


def test_images_past_the_time_limit_are_skipped_and_the_file_is_ready(
    engine: Engine, store: FileStore
) -> None:
    data = make_pdf([FakePage("Fake lecture one", picture=PICTURE_TEXT)])
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)
    # Far less than the time needed to start the child process and load the models.
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    assert [row[2:4] for row in page_rows(engine, file_id)] == [
        (
            (
                "Fake lecture one\n\n"
                f"[Image text, page 1: 1 image not read, {LIMIT_REACHED}]"
            ),
            False,
        )
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]


def test_large_images_of_files_inside_a_zip_are_read(
    engine: Engine, store: FileStore
) -> None:
    pptx_data = make_pptx([FakeSlide("Fake lab", picture=PICTURE_TEXT)])
    (slide,) = extract_pptx(pptx_data)
    # Stored: the generated pictures compress too well to be read.
    data = make_zip(
        [
            ("lab5/slides.pptx", pptx_data),
            ("lab5/spec.docx", make_docx(["Do this.", FakeImage(OTHER_PICTURE_TEXT)])),
        ],
        zipfile.ZIP_STORED,
    )
    file_id = queue_extract(engine, store, data, ext="zip")
    run_next_job(engine, store)
    assert job_rows(engine)[1][2] == {
        "images": [
            {"inner_path": "lab5/slides.pptx", "page_no": 1, "count": 1},
            {"inner_path": "lab5/spec.docx", "page_no": 1, "count": 1},
        ],
        "ocr_seconds_left": OCR_TIMEOUT_SECONDS,
    }

    run_next_job(engine, store)

    assert [row[:4] for row in page_rows(engine, file_id)[1:]] == [
        (
            "lab5/slides.pptx",
            1,
            f"{slide.text}\n\n[Image text, slide 1]\n{PICTURE_TEXT}",
            False,
        ),
        (
            "lab5/spec.docx",
            1,
            f"Do this.\n\n[Image text]\n{OTHER_PICTURE_TEXT}",
            False,
        ),
    ]
    assert file_row(engine, file_id).status == "ready"


# PNG and JPG files are OCR'd as one large image, with the limits of T074.
@pytest.mark.parametrize("ext", ["png", "jpg"])
def test_image_file_text_is_read_by_ocr(
    engine: Engine, store: FileStore, ext: str
) -> None:
    file_id = queue_extract(engine, store, text_image_file(PICTURE_TEXT, ext), ext=ext)
    run_next_job(engine, store)

    run_next_job(engine, store)

    assert page_rows(engine, file_id) == [
        ("", 1, f"[Image text]\n{PICTURE_TEXT}", False, True, ORIGINAL)
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.page_count, file.error) == ("ready", 1, None)
    with engine.connect() as connection:
        found = connection.execute(
            text(
                "SELECT page_no FROM file_pages WHERE file_id = :file_id"
                " AND to_tsvector('simple', text) @@ plainto_tsquery('simple', :query)"
            ),
            {"file_id": file_id, "query": "quarterly marks"},
        ).scalars()
        assert list(found) == [1]


def test_image_inside_a_zip_is_read_by_ocr(engine: Engine, store: FileStore) -> None:
    png = text_picture(PICTURE_TEXT).tobytes("png")
    data = make_zip([("lab5/marks.png", png)], zipfile.ZIP_STORED)
    file_id = queue_extract(engine, store, data, ext="zip")
    run_next_job(engine, store)

    run_next_job(engine, store)

    image_path = f"inner/{hashlib.sha256(png).hexdigest()}.png"
    assert page_rows(engine, file_id)[1:] == [
        ("lab5/marks.png", 1, f"[Image text]\n{PICTURE_TEXT}", False, True, image_path)
    ]
    assert file_row(engine, file_id).status == "ready"


def test_image_file_over_the_size_cap_is_skipped(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cap below the picture's 600 x 400 pixels stands in for the 50-megapixel one.
    monkeypatch.setattr("giu_cms_mcp.extract.image.MAX_IMAGE_PIXELS", 1000)
    calls: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", in_process_child(9, calls))
    file_id = queue_extract(
        engine, store, text_picture(PICTURE_TEXT).tobytes("png"), ext="png"
    )
    run_next_job(engine, store)

    run_next_job(engine, store)

    assert calls == [("ocr_embedded_picture", ("", 1, 0))]
    assert page_rows(engine, file_id) == [("", 1, "", False, True, ORIGINAL)]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    assert [row[:2] for row in job_rows(engine)] == [
        ("extract", "done"),
        ("ocr", "done"),
    ]


def test_image_file_past_the_time_limit_is_noted_and_the_file_is_ready(
    engine: Engine, store: FileStore
) -> None:
    file_id = queue_extract(
        engine, store, text_picture(PICTURE_TEXT).tobytes("png"), ext="png"
    )
    run_next_job(engine, store)
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    assert page_rows(engine, file_id) == [
        ("", 1, f"[Image text: not read, {LIMIT_REACHED}]", False, True, ORIGINAL)
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)


# OCR in batches (T101).


def fake_ocr_child(seconds_used: float, timeouts: list[float]) -> type:
    """An `OcrChild` that answers in the test process without running OCR: page `n`
    reads as "Fake OCR page n" and every image as `PICTURE_TEXT`. It records each
    batch's time limit in `timeouts` and reports `seconds_used`; with no time left it
    reaches the limit at once, as the real child does."""

    class FakeChild:
        def __init__(
            self, documents: Mapping[str, tuple[str, bytes]], timeout: float
        ) -> None:
            self.timeout = timeout
            self.seconds_used = 0.0

        def __enter__(self) -> Self:
            timeouts.append(self.timeout)
            return self

        def __exit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            traceback: TracebackType | None,
        ) -> None:
            self.seconds_used = seconds_used

        def call(self, function: Callable[..., Any], *args: Any) -> Any:
            if self.timeout <= 0:
                raise OcrTimeout
            if function is ocr_document_pages:
                _, page_nos = args
                return {page_no: f"Fake OCR page {page_no}" for page_no in page_nos}
            return PICTURE_TEXT

    return FakeChild


def scanned_pdf(count: int) -> bytes:
    return make_pdf(
        [FakePage(f"Fake scan {n}", scanned=True) for n in range(1, count + 1)]
    )


def ocr_jobs(engine: Engine) -> list[tuple[Any, ...]]:
    return [row for row in job_rows(engine) if row[0] == "ocr"]


def test_ocr_runs_in_batches_whose_pages_can_be_read_when_each_is_done(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = queue_extract(engine, store, scanned_pdf(12))
    run_next_job(engine, store)
    assert [
        [page["page_no"] for page in row[2]["pages"]] for row in ocr_jobs(engine)
    ] == [[1, 2, 3, 4, 5], [6, 7, 8, 9, 10], [11, 12]]
    timeouts: list[float] = []
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", fake_ocr_child(60, timeouts))

    run_next_job(engine, store)

    assert [row[2:4] for row in page_rows(engine, file_id)] == [
        *((f"Fake OCR page {n}", True) for n in range(1, 6)),
        *(("", False) for _ in range(6, 13)),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.text_sha256) == ("processing", None)
    # The 60 seconds the first batch used are taken off the batches still queued.
    assert [(row[1], row[2]["ocr_seconds_left"]) for row in ocr_jobs(engine)] == [
        ("done", OCR_TIMEOUT_SECONDS),
        ("queued", OCR_TIMEOUT_SECONDS - 60),
        ("queued", OCR_TIMEOUT_SECONDS - 60),
    ]

    run_next_job(engine, store)
    run_next_job(engine, store)

    assert timeouts == [300, 240, 180]
    assert [row[1] for row in ocr_jobs(engine)] == ["done"] * 3
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    # The same fingerprint as when one job read the whole file (T080).
    text = " ".join(f"fake ocr page {n}" for n in range(1, 13))
    assert file.text_sha256 == hashlib.sha256(text.encode()).hexdigest()


def test_a_file_s_batches_share_the_worker_s_ocr_child(
    engine: Engine, store: FileStore
) -> None:
    file_id = queue_extract(engine, store, scanned_pdf(6))
    process = OcrProcess()
    handlers = job_handlers(engine, store, process)
    try:
        assert run_one(engine, "worker-a", handlers)
        assert run_one(engine, "worker-a", handlers)
        kept = process.pool
        assert kept is not None
        assert process.file_id == file_id
        assert run_one(engine, "worker-a", handlers)
        assert process.pool is kept
    finally:
        process.close()

    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)
    texts = [row[2] for row in page_rows(engine, file_id)]
    assert all(f"Fake scan {n}" in text for n, text in enumerate(texts, start=1))


def test_an_extract_job_runs_before_the_remaining_ocr_batches(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue_extract(engine, store, scanned_pdf(7))
    run_next_job(engine, store)
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", fake_ocr_child(1, []))
    run_next_job(engine, store)
    with engine.begin() as connection:
        other_file = connection.execute(
            insert(files)
            .values(
                url="/Uploads/2617/70/1/other.pdf",
                ext="pdf",
                size_bytes=0,
                sha256="1" * 64,
                original_path="originals/other.pdf",
            )
            .returning(files.c.id)
        ).scalar_one()
        extract = queue_job(connection, kind="extract", file_id=other_file, payload={})

    job = claim_job(engine, "worker-b")

    assert job is not None and job.id == extract
    assert [row[1] for row in ocr_jobs(engine)] == ["done", "queued"]


def test_a_batch_with_no_time_left_leaves_its_pages_unread_and_the_file_is_ready(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = queue_extract(engine, store, scanned_pdf(7))
    run_next_job(engine, store)
    timeouts: list[float] = []
    monkeypatch.setattr(
        "giu_cms_mcp.worker.ocr.OcrChild", fake_ocr_child(400, timeouts)
    )
    run_next_job(engine, store)

    run_next_job(engine, store)

    assert timeouts == [300, 0]
    assert [(row[1], row[3]) for row in ocr_jobs(engine)] == [
        ("done", None),
        ("done", None),
    ]
    file = file_row(engine, file_id)
    assert (file.status, file.error, file.text_sha256) == ("ready", None, None)
    assert [row[2] for row in page_rows(engine, file_id)][4:] == [
        "Fake OCR page 5",
        PAGE_NOT_READ,
        PAGE_NOT_READ,
    ]


def test_images_of_a_batch_with_no_time_left_are_skipped_and_the_file_is_ready(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = make_pdf([FakePage(f"Typed {n}", picture=PICTURE_TEXT) for n in range(1, 7)])
    file_id = queue_extract(engine, store, data)
    run_next_job(engine, store)
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", fake_ocr_child(400, []))

    run_next_job(engine, store)
    run_next_job(engine, store)

    texts = [row[2] for row in page_rows(engine, file_id)]
    assert texts[4] == f"Typed 5\n\n[Image text, page 5]\n{PICTURE_TEXT}"
    assert (
        texts[5]
        == f"Typed 6\n\n[Image text, page 6: 1 image not read, {LIMIT_REACHED}]"
    )
    assert [row[1] for row in ocr_jobs(engine)] == ["done", "done"]
    file = file_row(engine, file_id)
    assert (file.status, file.error) == ("ready", None)


def test_a_failed_batch_fails_the_file_s_queued_batches(
    engine: Engine, store: FileStore
) -> None:
    file_id = queue_extract(engine, store, scanned_pdf(12))
    run_next_job(engine, store)
    store.path(ORIGINAL).unlink()

    run_next_job(engine, store)

    error = "The original file is missing from the file store."
    assert [(row[1], row[3]) for row in ocr_jobs(engine)] == [("failed", error)] * 3
    assert file_row(engine, file_id).error == error
    assert not run_one(engine, "worker-a", job_handlers(engine, store))


def test_extracting_again_supersedes_the_queued_ocr_batches(
    engine: Engine, store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = queue_extract(engine, store, scanned_pdf(7))
    run_next_job(engine, store)
    monkeypatch.setattr("giu_cms_mcp.worker.ocr.OcrChild", fake_ocr_child(1, []))
    run_next_job(engine, store)
    with engine.begin() as connection:
        queue_job(
            connection, kind="extract", file_id=file_id, payload={"path": ORIGINAL}
        )

    run_next_job(engine, store)

    assert [(row[1], row[3]) for row in ocr_jobs(engine)] == [
        ("done", None),
        ("failed", SUPERSEDED_ERROR),
        ("queued", None),
        ("queued", None),
    ]
    assert file_row(engine, file_id).status == "processing"
