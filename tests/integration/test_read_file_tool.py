"""`read_file` (T039) end to end: the fake CMS, Postgres, the file store and the worker's
jobs, run while `read_file` waits on a fake clock."""

import re
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from zipfile import ZIP_STORED

import pytest
from fake_cms import FakeCms
from file_reading import (
    COURSE,
    PDF_URL,
    PPTX_URL,
    ZIP_URL,
    FakeClock,
    forget_seen_files,
    reader,
    run_remaining_jobs,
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
    text_image_file,
)
from mcp.types import CallToolResult
from sqlalchemy import Engine, text
from tool_harness import CMS, call, dev_server, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.store.download import FileDownloader
from giu_cms_mcp.store.reader import POLL_SECONDS, FileReader
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools.compact import CHARS_PER_TOKEN, TOKEN_BUDGET
from giu_cms_mcp.worker.loop import run_one
from giu_cms_mcp.worker.ocr import handle_ocr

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
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    clock: FakeClock | None = None,
    /,
    **arguments: object,
) -> tuple[CallToolResult, FakeClock]:
    clock = clock or FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))
    return call(server, "read_file", **arguments), clock


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


UNCHECKED = (
    "not checked for drawings yet; reading this part again in a few minutes attaches"
    " the important ones. If the text refers to a figure you don't have, use "
)


def test_a_pdf_returns_its_pages_with_markers_and_notes(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [FakePage("Fake lecture one"), FakePage("Diagram below", image=True)]
    )
    serve(fake_cms, {PDF_URL: pdf})

    result, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    view = "view_page(course=2617, season=70, contentId=5001, page={})"
    assert ok(result) == (
        "## 1. Lecture 9 slides (`contentId: 5001`)\n\n"
        "File `GIU_2617_70_9001_20261130120000.pdf` in CSEN 401 \N{EN DASH} "
        "Example Programming Lab (`courseId: 2617`, `seasonId: 70`)\n\n"
        "_2 pages, about 200 tokens: 1 call to read it all._\n\n"
        "### Page 1\n\nFake lecture one\n\n"
        "### Page 2\n\nDiagram below\n\n"
        f"_Page 2: may hold a drawing or picture. Use `{view.format(2)}` to see it._"
        f"\n\n_Page 1: {UNCHECKED}`{view.format(1)}` to see its page._\n\n"
        "---\nRead pages 1\N{EN DASH}2 of 2. End of file: all 2 pages read."
    )


def long_pdf(pages: int) -> bytes:
    """A PDF of `pages` pages of about 1,300 characters each, none of it a repeated
    header or footer."""
    return make_pdf(
        [
            FakePage(
                "\n".join(
                    [f"Fake section {n * 3 + 1000}"]
                    + [
                        f"Fake fact {n * 100 + i}: lists, trees and heaps"
                        for i in range(25)
                    ]
                )
            )
            for n in range(1, pages + 1)
        ]
    )


NEXT = re.compile(r'(pages|slides)="(\d+)-(\d+)"\)`$')
MARKER = re.compile(r"^### (?:Page|Slide)s? (\d+)(?:\N{EN DASH}(\d+))?", re.MULTILINE)


def walk(
    fake_cms: FakeCms, engine: Engine, store: FileStore, **arguments: object
) -> list[str]:
    """Every chunk a reader following the footers' calls gets, from `arguments`."""
    outputs = []
    while True:
        result, _ = read(fake_cms, engine, store, **arguments)
        output = ok(result)
        outputs.append(output)
        assert len(outputs) < 50, "the next calls never reach the end"
        found = NEXT.search(output)
        if found is None:
            return outputs
        arguments = {**arguments, found[1]: f"{found[2]}-{found[3]}"}


def numbers_read(outputs: list[str]) -> list[int]:
    numbers: list[int] = []
    for output in outputs:
        for first, last in MARKER.findall(output):
            numbers.extend(range(int(first), int(last or first) + 1))
    return numbers


def later(noun: str = "pages") -> str:
    """What a footer says while the worker hasn't looked at the next pages (T147)."""
    return f"The {noun} after this may have images too."


def assert_read_whole(outputs: list[str], total: int, noun: str = "pages") -> None:
    """Each page read exactly once, each call within the budget, and every footer
    but the last saying the file is not finished."""
    assert numbers_read(outputs) == list(range(1, total + 1))
    every = f"all {total} {noun if total != 1 else noun[:-1]}"
    calls = "1 call" if len(outputs) == 1 else f"about {len(outputs)} calls"
    assert f"_{total} {noun if total != 1 else noun[:-1]}, about " in outputs[0]
    assert f"tokens: {calls} to read it all._" in outputs[0]
    for output in outputs[:-1]:
        assert len(output) <= TOKEN_BUDGET * CHARS_PER_TOKEN
        assert f"Not the end of the file. {later(noun)} Next: `read_file(" in output
    assert len(outputs[-1]) <= TOKEN_BUDGET * CHARS_PER_TOKEN
    assert outputs[-1].endswith(f"End of file: {every} read.")


def test_a_200_page_pdf_is_read_in_token_budgeted_chunks(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: long_pdf(200)})

    outputs = walk(fake_cms, engine, store, contentId=5001, **COURSE)

    assert_read_whole(outputs, 200)
    assert len(outputs) > 2
    first = outputs[0]
    assert first.startswith("## 1. Lecture 9 slides (`contentId: 5001`)\n\n")
    assert "\n\n_200 pages, about " in first
    [last] = re.findall(r"Read pages 1\N{EN DASH}(\d+) of 200", first)
    assert first.endswith(
        f"Read pages 1\N{EN DASH}{last} of 200 ({int(last) // 2}%). "
        f"Not the end of the file. {later()} Next: "
        f'`read_file(course=2617, season=70, contentId=5001, pages="{int(last) + 1}-200")`'
    )
    # A chunk is as long as fits: about 10,000 tokens, never far below.
    assert len(first) > (TOKEN_BUDGET - 1000) * CHARS_PER_TOKEN
    # Only a chunk starting at page 1 has the size line.
    assert all(", about " not in output.split("###")[0] for output in outputs[1:])
    # Downloaded once, for all the calls.
    assert page_requests(fake_cms).count(f"{CMS}{PDF_URL}") == 1


def test_a_small_range_is_returned_as_asked(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: long_pdf(60)})

    result, _ = read(fake_cms, engine, store, contentId=5001, pages="24-40", **COURSE)

    output = ok(result)
    assert numbers_read([output]) == list(range(24, 41))
    assert "_60 pages" not in output
    assert output.endswith(
        "---\nRead pages 24\N{EN DASH}40 of 60 (66%). Not the end of the file. "
        f"{later()} Pages 41\N{EN DASH}60 not read yet: "
        '`read_file(course=2617, season=70, contentId=5001, pages="41-60")`'
    )


def test_a_large_range_is_cut_and_continued_to_its_end(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: long_pdf(200)})

    outputs = walk(fake_cms, engine, store, contentId=5001, pages="21-150", **COURSE)

    # The asked range is read to its end, then the footer names the rest of the file.
    ends = [int(found[3]) for found in map(NEXT.search, outputs[:-1]) if found]
    done = ends.index(200)
    assert done > 0
    assert ends[:done] == [150] * done
    [start] = re.findall(r"Read pages (\d+)\N{EN DASH}150 of 200", outputs[done])
    assert outputs[done].endswith(
        f"---\nRead pages {start}\N{EN DASH}150 of 200 (75%). Not the end of the "
        f"file. {later()} Pages 151\N{EN DASH}200 not read yet: "
        '`read_file(course=2617, season=70, contentId=5001, pages="151-200")`'
    )
    assert numbers_read(outputs[: done + 1]) == list(range(21, 151))
    assert numbers_read(outputs[done + 1 :]) == list(range(151, 201))
    assert outputs[-1].endswith("End of file: all 200 pages read.")


def test_a_one_page_file_is_one_call(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Only page")])})

    result, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    output = ok(result)
    assert "_1 page, about 100 tokens: 1 call to read it all._" in output
    assert output.endswith("---\nRead page 1 of 1. End of file: all 1 page read.")


def test_a_page_past_the_end_is_not_found(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Only page")])})

    result, _ = read(fake_cms, engine, store, contentId=5001, pages=3, **COURSE)

    assert result.is_error
    assert "**Error `not_found`:** This file has 1 page;" in result_text(result)


def test_a_scanned_pdf_is_read_in_part_while_ocr_runs(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [
            FakePage("Typed page"),
            FakePage("Fake scanned exam question", scanned=True),
            FakePage("Typed answer"),
            FakePage("Fake scanned answer", scanned=True),
        ]
    )
    serve(fake_cms, {PDF_URL: pdf})

    # Extraction is done, so the typed pages come back without waiting for OCR.
    clock = FakeClock(engine, store, ocr=False)
    partial_read, _ = read(fake_cms, engine, store, clock, contentId=5001, **COURSE)
    run_remaining_jobs(engine, store)
    complete, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)

    again = 'read_file(course=2617, season=70, contentId=5001, pages="2-4")'
    view = "view_page(course=2617, season=70, contentId=5001, page=1)"
    output = ok(partial_read)
    # Pages waiting for OCR are listed, never shown as pages with no text (T085).
    assert "### Page 2" not in output
    assert "no text" not in output
    assert output.endswith(
        "### Page 1\n\nTyped page\n\n### Page 3\n\nTyped answer\n\n"
        "_Pages 2, 4: OCR still running \N{EM DASH} read this file again later "
        "for their text._\n\n"
        f"_Pages 1, 3: {UNCHECKED}`{view}` to see its page._\n\n"
        "---\nRead pages 1\N{EN DASH}4 of 4. End of file, but pages 2, 4 are still "
        f"being read: read them again later with `{again}`."
    )
    output = ok(complete)
    assert "### Page 2\n\nFake scanned exam question\n\n_(text from OCR)_" in output
    assert "still being read" not in output
    assert output.endswith(
        "Read pages 1\N{EN DASH}4 of 4. End of file: all 4 pages read."
    )


def test_pages_ocr_did_not_reach_are_named_and_never_counted_as_read(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [
            FakePage("Typed page"),
            *(FakePage(f"Fake scan {n}", scanned=True) for n in range(2, 6)),
            FakePage("Typed answer"),
        ]
    )
    serve(fake_cms, {PDF_URL: pdf})
    clock = FakeClock(engine, store, ocr=False)
    read(fake_cms, engine, store, clock, contentId=5001, **COURSE)
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}
    assert run_one(engine, "worker-a", handlers)

    whole, _ = read(fake_cms, engine, store, contentId=5001, **COURSE)
    unread_page, _ = read(fake_cms, engine, store, contentId=5001, pages=3, **COURSE)
    last_page, _ = read(fake_cms, engine, store, contentId=5001, pages=6, **COURSE)

    view = "view_page(course=2617, season=70, contentId=5001, {})"
    unread = view.format('pages="2-5"')
    end = (
        "End of file, but pages 2\N{EN DASH}5 were not read, OCR reached the "
        f"5-minute limit for this file: see them with `{unread}`, or tell "
        "the student they are missing."
    )
    assert ok(whole).endswith(
        "### Page 1\n\nTyped page\n\n### Page 6\n\nTyped answer\n\n"
        "_Pages 2\N{EN DASH}5: **not read**, OCR reached the 5-minute limit for "
        f"this file. Use `{unread}` to see them._\n\n"
        f"_Pages 1, 6: {UNCHECKED}`{view.format('page=1')}` to see its page._\n\n"
        f"---\nRead pages 1\N{EN DASH}6 of 6. {end}"
    )
    assert "### Page 3" not in ok(unread_page)
    assert (
        "_Page 3: **not read**, OCR reached the 5-minute limit for this file. Use "
        f"`{view.format('page=3')}` to see it._"
    ) in ok(unread_page)
    # Only page 6 is loaded, and its footer still doesn't call the file complete.
    assert ok(last_page).endswith(f"Read page 6 of 6. {end}")


def test_a_pending_embedded_image_is_named_by_its_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [FakePage("Fake lecture one", picture="Quarterly lab marks"), FakePage("Two")]
    )
    serve(fake_cms, {PDF_URL: pdf})

    clock = FakeClock(engine, store, ocr=False)
    result, _ = read(fake_cms, engine, store, clock, contentId=5001, pages=2, **COURSE)
    partial_read, _ = read(fake_cms, engine, store, clock, contentId=5001, **COURSE)

    again = "read_file(course=2617, season=70, contentId=5001, pages=1)"
    # The pending page is outside the chunk, so only the footer mentions it.
    assert "image text" not in ok(result)
    assert ok(result).endswith(f"read it again later with `{again}`.")
    output = ok(partial_read)
    assert "### Page 1\n\nFake lecture one\n\n" in output
    assert "_Page 1: image text still being read._" in output
    assert output.endswith(
        "Read pages 1\N{EN DASH}2 of 2. End of file, but page 1 is still being "
        f"read: read it again later with `{again}`."
    )


def test_a_zip_with_ocr_pending_names_its_files_to_read_again(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    inner = make_pdf([FakePage("Fake scanned solution", scanned=True)])
    # Stored: the generated scans are raw pixels, which compress too well to be read.
    serve(fake_cms, {ZIP_URL: make_zip([("lab5/scan.pdf", inner)], ZIP_STORED)})

    clock = FakeClock(engine, store, ocr=False)
    zipped: dict[str, object] = {"contentId": 5002, **COURSE}
    listing, _ = read(fake_cms, engine, store, clock, **zipped)
    inner_file, _ = read(
        fake_cms, engine, store, clock, inner_path="lab5/scan.pdf", **zipped
    )

    again = (
        'read_file(course=2617, season=70, contentId=5002, inner_path="lab5/scan.pdf"'
    )
    assert ok(listing).endswith(
        "End of file, but 1 file in this ZIP is still being read: read it again "
        f"later with `{again})`."
    )
    output = ok(inner_file)
    assert (
        "_Page 1: OCR still running \N{EM DASH} read this file again later for its text._"
        in output
    )
    assert output.endswith(f"read it again later with `{again}, pages=1)`.")


def test_a_pptx_returns_slides(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pptx = make_pptx([FakeSlide(title=f"Fake slide {n}") for n in range(1, 23)])
    serve(fake_cms, {PPTX_URL: pptx})

    result, _ = read(fake_cms, engine, store, contentId=4990, **COURSE)

    output = ok(result)
    assert "_22 slides, about " in output
    assert "### Slide 1\n\nFake slide 1" in output
    assert "### Page" not in output
    assert output.endswith(
        "---\nRead slides 1\N{EN DASH}22 of 22. End of file: all 22 slides read."
    )


def test_a_long_pptx_is_read_in_chunks_of_slides(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pptx = make_pptx(
        [
            FakeSlide(
                title=f"Fake topic {n * 3 + 500}",
                texts=[f"Fake point {n * 100 + i} about graphs" for i in range(30)],
            )
            for n in range(1, 81)
        ]
    )
    serve(fake_cms, {PPTX_URL: pptx})

    outputs = walk(fake_cms, engine, store, contentId=4990, **COURSE)

    assert_read_whole(outputs, 80, "slides")
    assert len(outputs) > 1
    assert 'slides="' in outputs[0].rsplit("\n", 1)[-1]


def test_a_docx_and_an_xlsx_return_text(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    docx_url = PDF_URL.replace(".pdf", ".docx")
    serve(
        fake_cms,
        {docx_url: make_docx([FakeHeading("Fake notes"), "A fake paragraph."])},
        swap=docx_url,
    )
    docx = walk(fake_cms, engine, store, contentId=5001, **COURSE)
    assert "### Page 1\n\n# Fake notes\n\nA fake paragraph." in docx[0]
    assert_read_whole(docx, 1)

    xlsx_url = PDF_URL.replace(".pdf", ".xlsx")
    sheet = FakeSheet("Marks", [["Name", "Mark"], ["Fake student", "90"]])
    serve(fake_cms, {xlsx_url: make_xlsx([sheet])}, swap=xlsx_url)
    xlsx = walk(fake_cms, engine, store, contentId=5001, **COURSE)
    assert "### Page 1\n\n# Sheet: Marks" in xlsx[0]
    assert "| Fake student | 90 |" in xlsx[0]
    assert_read_whole(xlsx, 1)


def test_a_text_file_and_an_image_are_read_whole(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    txt_url = PDF_URL.replace(".pdf", ".txt")
    serve(fake_cms, {txt_url: b"Fake plain notes\nSecond line"}, swap=txt_url)
    txt = walk(fake_cms, engine, store, contentId=5001, **COURSE)
    assert "Fake plain notes\nSecond line" in txt[0]
    assert_read_whole(txt, 1)

    png_url = PDF_URL.replace(".pdf", ".png")
    serve(fake_cms, {png_url: text_image_file("FAKE IMAGE TEXT", "png")}, swap=png_url)
    # The first read only gets the image extracted; its OCR batch runs after (T101).
    read(fake_cms, engine, store, contentId=5001, **COURSE)
    run_remaining_jobs(engine, store)
    png = walk(fake_cms, engine, store, contentId=5001, **COURSE)
    assert_read_whole(png, 1)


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


def test_a_long_file_in_a_zip_is_read_in_chunks(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {ZIP_URL: make_zip([("lab5/notes.pdf", long_pdf(60))])})

    outputs = walk(
        fake_cms, engine, store, contentId=5002, inner_path="lab5/notes.pdf", **COURSE
    )

    assert_read_whole(outputs, 60)
    assert len(outputs) > 1
    assert 'inner_path="lab5/notes.pdf", pages="' in outputs[0].rsplit("\n", 1)[-1]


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
    message = result_text(result)
    assert message.startswith(
        "Error executing tool read_file: **Error `still_processing`:** "
        "This file is still being read"
    )
    assert "has **not** been read yet" in message
    assert "Read the other files that are ready first, then call " in message
    assert (
        '`read_file(course=2617, season=70, contentId=5001, pages="1-5")` again'
    ) in message
    assert "Don't answer as if this file had been read" in message
    assert clock.now == 20
    assert set(clock.waits) == {POLL_SECONDS}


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
    forget_seen_files(engine)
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
