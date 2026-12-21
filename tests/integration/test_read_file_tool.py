"""`read_file` (T039) end to end: the fake CMS, Postgres, the file store and the worker's
jobs, run while `read_file` waits on a fake clock."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_cms import FakeCms
from file_reading import (
    COURSE,
    PDF_URL,
    PPTX_URL,
    ZIP_URL,
    FakeClock,
    reader,
    serve,
)
from generated_files import (
    FakeHeading,
    FakePage,
    FakeSheet,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
)
from mcp.types import CallToolResult
from sqlalchemy import Engine, text
from tool_harness import CMS, call, dev_server, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.store.download import FileDownloader
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.volume import FileStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE archive_entries, jobs, file_pages, files, file_access "
                "RESTART IDENTITY"
            )
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def read(
    fake_cms: FakeCms, engine: Engine, store: FileStore, **arguments: object
) -> tuple[CallToolResult, FakeClock]:
    clock = FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))
    return call(server, "read_file", **arguments), clock


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


def test_a_pdf_returns_its_pages_with_markers_and_notes(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [FakePage("Fake lecture one"), FakePage("Diagram below", image=True)]
    )
    serve(fake_cms, {PDF_URL: pdf})

    result, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    view = "view_page(course=2617, season=70, contentId=5001, page=2)"
    assert ok(result) == (
        "## 1. Lecture 9 slides (`contentId: 5001`)\n\n"
        "File `GIU_2617_70_9001_20261130120000.pdf` in CSEN 401 \N{EN DASH} "
        "Example Programming Lab (`courseId: 2617`, `seasonId: 70`)\n\n"
        "### Page 1\n\nFake lecture one\n\n"
        "### Page 2\n\nDiagram below\n\n"
        f"_(this page has images: use `{view}` to see them)_\n\n"
        "---\nShowing pages 1\N{EN DASH}2 of 2. End of file."
    )


def test_a_200_page_pdf_returns_20_pages_and_the_next_call(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf([FakePage(f"Fake page {n}") for n in range(1, 201)])
    serve(fake_cms, {PDF_URL: pdf})

    first, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    middle, _ = read(fake_cms, engine, store, contentId=5001, pages="21-40", **COURSE)
    last, _ = read(fake_cms, engine, store, contentId=5001, pages="190-250", **COURSE)

    output = ok(first)
    assert "### Page 20\n\nFake page 20" in output
    assert "### Page 21" not in output
    assert output.endswith(
        "---\nShowing pages 1\N{EN DASH}20 of 200. Next: "
        '`read_file(course=2617, season=70, contentId=5001, pages="21-40")`'
    )
    assert "### Page 21\n\nFake page 21" in ok(middle)
    assert ok(middle).endswith('pages="41-60")`')
    assert ok(last).endswith(
        "---\nShowing pages 190\N{EN DASH}200 of 200. End of file."
    )
    # Downloaded once, for all three calls.
    assert page_requests(fake_cms).count(f"{CMS}{PDF_URL}") == 1


def test_a_page_past_the_end_is_not_found(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Only page")])})

    result, _ = read(fake_cms, engine, store, contentId=5001, pages=3, **COURSE)

    assert result.is_error
    assert "**Error `not_found`:** This file has 1 page;" in result_text(result)


def test_a_scanned_pdf_returns_its_ocr_text(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [FakePage("Typed page"), FakePage("Fake scanned exam question", scanned=True)]
    )
    serve(fake_cms, {PDF_URL: pdf})

    result, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    output = ok(result)
    assert "### Page 1\n\nTyped page" in output
    assert "### Page 2\n\nFake scanned exam question\n\n_(text from OCR)_" in output


def test_a_pptx_returns_slides(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pptx = make_pptx([FakeSlide(title=f"Fake slide {n}") for n in range(1, 23)])
    serve(fake_cms, {PPTX_URL: pptx})

    result, _ = read(fake_cms, engine, store, contentId=4990, **COURSE)

    output = ok(result)
    assert "### Slide 1\n\nFake slide 1" in output
    assert "### Page" not in output
    assert output.endswith(
        "---\nShowing slides 1\N{EN DASH}20 of 22. Next: "
        '`read_file(course=2617, season=70, contentId=4990, slides="21-22")`'
    )


def test_a_docx_and_an_xlsx_return_text(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    docx_url = PDF_URL.replace(".pdf", ".docx")
    serve(
        fake_cms,
        {docx_url: make_docx([FakeHeading("Fake notes"), "A fake paragraph."])},
        swap=docx_url,
    )
    docx, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    assert "### Page 1\n\n# Fake notes\n\nA fake paragraph." in ok(docx)

    xlsx_url = PDF_URL.replace(".pdf", ".xlsx")
    sheet = FakeSheet("Marks", [["Name", "Mark"], ["Fake student", "90"]])
    serve(fake_cms, {xlsx_url: make_xlsx([sheet])}, swap=xlsx_url)
    xlsx, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    output = ok(xlsx)
    assert "### Page 1\n\n# Sheet: Marks" in output
    assert "| Fake student | 90 |" in output


def test_a_zip_returns_its_listing_then_an_inner_file(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    inner = make_pdf([FakePage("Fake solution")])
    serve(fake_cms, {ZIP_URL: make_zip([("lab5/solution.pdf", inner)])})

    listing, _ = read(fake_cms, engine, store, contentId=5002, **COURSE)
    inner_file, _ = read(
        fake_cms,
        engine,
        store,
        contentId=5002,
        inner_path="lab5/solution.pdf",
        **COURSE,
    )
    missing, _ = read(
        fake_cms, engine, store, contentId=5002, inner_path="lab5/other.pdf", **COURSE
    )

    output = ok(listing)
    assert "# ZIP listing: 1 file" in output
    assert "lab5/solution.pdf" in output
    assert 'inner_path="folder/file.pdf"' in output
    assert 'inner_path: "lab5/solution.pdf"' in ok(inner_file)
    assert "### Page 1\n\nFake solution" in ok(inner_file)
    assert missing.is_error
    assert "**Error `not_found`:** No readable file" in result_text(missing)


def lecture_pdf() -> bytes:
    pages = [
        f"CSEN 401 Fake Lecture\nFake topic {n * 7}\nFake point {n * n}\nPage {n} of 6"
        for n in range(1, 6)
    ]
    # Page 6 adds one line to page 5: a build step.
    pages.append(pages[-1].replace("Page 5", "Fake extra\nPage 6"))
    return make_pdf([FakePage(page) for page in pages])


def stored_state(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                text(
                    "SELECT f.text_sha256, p.page_no, p.text, p.tsv::text "
                    "FROM files f JOIN file_pages p ON p.file_id = f.id "
                    "ORDER BY p.page_no"
                )
            )
        ]


def jobs(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT count(*) FROM jobs")).scalar_one())


def test_a_lecture_is_compact_at_read_time_and_nothing_stored_changes(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: lecture_pdf()})

    whole, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    before, queued = stored_state(engine), jobs(engine)
    again, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    step, _ = read(fake_cms, engine, store, contentId=5001, pages=5, **COURSE)

    output = ok(whole)
    assert ok(again) == output
    assert (
        "_On every page (shown once, # = page number):_ CSEN 401 Fake Lecture"
        " \N{MIDDLE DOT} Page # of 6"
    ) in output
    assert output.count("Fake Lecture") == 1
    assert "### Page 2\n\nFake topic 14\nFake point 4" in output
    assert (
        "### Pages 5\N{EN DASH}6 (build steps, fullest shown)\n\n"
        "Fake topic 35\nFake point 25\nFake extra"
    ) in output
    # One page read alone is shown as stored.
    assert "### Page 5\n\nCSEN 401 Fake Lecture\nFake topic 35" in ok(step)
    assert "Page 5 of 6" in ok(step)
    # Read time only: the stored text, its hash and its search index are as the
    # worker wrote them, and reading queues no job.
    assert stored_state(engine) == before
    assert "CSEN 401 Fake Lecture" in str(before[0][2])
    assert jobs(engine) == queued


def test_each_file_in_a_zip_is_compact_by_its_own_type(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    code = "def fake():\n    return 1  \n\n\n\n# CSEN 401 Fake Lecture\n"
    archive = make_zip(
        [("lab/slides.pdf", lecture_pdf()), ("lab/fake.py", code.encode())]
    )
    serve(fake_cms, {ZIP_URL: archive})

    pdf, _ = read(
        fake_cms, engine, store, contentId=5002, inner_path="lab/slides.pdf", **COURSE
    )
    source, _ = read(
        fake_cms, engine, store, contentId=5002, inner_path="lab/fake.py", **COURSE
    )

    assert ok(pdf).count("Fake Lecture") == 1
    assert "def fake():\n    return 1" in ok(source)
    assert "# CSEN 401 Fake Lecture" in ok(source)


def test_a_file_named_by_its_link_is_found_on_its_course_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})

    result, _ = read(fake_cms, engine, store, url=f"{CMS}{PDF_URL}")

    assert "(`contentId: 5001`)" in ok(result)
    assert "### Page 1\n\nFake lecture one" in ok(result)


def test_a_link_not_on_the_course_page_is_not_downloaded(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    other = "/Uploads/70/2617/9001/someone_elses_file.pdf"
    serve(fake_cms, {other: make_pdf([FakePage("Not yours")])})

    result, _ = read(fake_cms, engine, store, url=other)

    assert result.is_error
    assert "**Error `not_found`:** That file link is not on" in result_text(result)
    assert not [url for url in page_requests(fake_cms) if "/Uploads/" in url]


def test_a_file_not_extracted_in_20_seconds_is_still_processing(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})
    clock = FakeClock(engine, store, worker=False)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))

    result = call(server, "read_file", contentId=5001, pages="1-5", **COURSE)

    assert result.is_error
    assert result_text(result).startswith(
        "Error executing tool read_file: **Error `still_processing`:** "
    )
    assert result_text(result).endswith(
        '`read_file(course=2617, season=70, contentId=5001, pages="1-5")`'
    )
    assert clock.now == 20
    assert set(clock.waits) == {0.5}


def test_a_file_that_failed_extraction_is_unsupported(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: b"not a PDF at all"})

    result, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    assert result.is_error
    assert "**Error `unsupported`:**" in result_text(result)


def test_a_video_returns_its_link_only_and_is_not_downloaded(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})

    result, _ = read(fake_cms, engine, store, contentId=5003, **COURSE)

    output = ok(result)
    assert (
        "Video (link only): "
        "<https://cms.giu-uni.de/Uploads/70/2617/9001/"
        "GIU_2617_70_9001_20261130140000.mp4>"
    ) in output
    assert "### Page" not in output
    assert not [url for url in page_requests(fake_cms) if "/Uploads/" in url]


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"contentId": 5001}, "Give the file's course too"),
        ({"contentId": 9999, **COURSE}, "Content 9999 is not on the course page"),
        ({"contentId": 5004, **COURSE}, "Content 5004 has no file to read."),
        ({"url": "https://example.com/a.pdf"}, "url must be a CMS file link"),
        ({"contentId": 5001, "pages": "1-2", "slides": "1-2", **COURSE}, "not both"),
        ({"contentId": 5001, "pages": "two", **COURSE}, "pages (or slides) must be"),
    ],
)
def test_bad_arguments_are_not_found(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    arguments: dict[str, object],
    message: str,
) -> None:
    serve(fake_cms, {})

    result, _ = read(fake_cms, engine, store, **arguments)

    assert result.is_error
    assert "**Error `not_found`:** " in result_text(result)
    assert message in result_text(result)


def test_a_server_without_a_file_reader_says_reading_is_not_set_up(
    fake_cms: FakeCms,
) -> None:
    result = call(dev_server(fake_cms), "read_file", contentId=5001, **COURSE)

    assert result.is_error
    assert result_text(result).endswith(
        "**Error `unsupported`:** Reading files isn't set up on this server."
    )
    assert page_requests(fake_cms) == []


def test_a_stored_file_is_read_only_when_it_is_on_the_callers_course_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    """D06: files are shared across students, so a student whose course page doesn't
    list a file never gets its text, even when another student's read stored it."""
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake private lecture")])})
    first, _ = read(fake_cms, engine, store, url=PDF_URL)
    assert "Fake private lecture" in ok(first)

    serve(fake_cms, {}, swap=PDF_URL.replace(".pdf", "_other.pdf"))
    by_link, _ = read(fake_cms, engine, store, url=PDF_URL)
    by_id, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    assert by_link.is_error
    assert "Fake private lecture" not in result_text(by_link)
    assert "Fake private lecture" not in result_text(by_id)


def test_a_file_over_the_download_limit_is_too_large(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})
    clock = FakeClock(engine, store)
    downloader = FileDownloader(engine, store, DownloadLimits(max_bytes=100))
    file_reader = FileReader(downloader, engine, clock=clock.time, sleep=clock.sleep)

    result = call(
        dev_server(fake_cms, file_reader=file_reader),
        "read_file",
        contentId=5001,
        **COURSE,
    )

    assert result.is_error
    assert "**Error `too_large`:**" in result_text(result)
    assert clock.waits == []
