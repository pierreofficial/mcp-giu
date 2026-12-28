"""`outline` (T086) end to end: a course's files by week with their state and size,
and one file's pages, slides, sheet parts or ZIP entries, on the fake CMS, Postgres
and the file store. Nothing is downloaded or queued by `outline` itself."""

import asyncio
import re
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from zipfile import ZIP_STORED

import pytest
from archive_rows import add_archive_file
from fake_cms import FakeCms, Page
from file_reading import (
    COURSE,
    PDF_URL,
    ZIP_URL,
    FakeClock,
    reader,
    run_remaining_jobs,
    serve,
)
from generated_files import (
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
from mcp.client import Client
from mcp.types import CallToolResult
from reading_fixtures import course_c, place, serve_course
from sqlalchemy import Engine, text
from tool_harness import MemoryCache, call, dev_server, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.ai_apps import ImageMode
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.skills import SKILLS, rules
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.settings import STUDY_SKILLS_PAUSED, write_flag
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import run_one
from giu_cms_mcp.worker.ocr import handle_ocr

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

UNLIMITED = 1_000_000
SYNC = "`sync(course=2617, season=70, include_files=true)`"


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


def server(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    worker: bool = True,
    cache: MemoryCache | None = None,
    ocr: bool = True,
    app: str | None = None,
) -> GiuServer:
    clock = FakeClock(engine, store, worker=worker, ocr=ocr)
    return dev_server(
        fake_cms,
        file_reader=reader(engine, store, clock),
        cache=cache,
        archive_search=ArchiveSearch(engine),
        rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
        client_name=app,
    )


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


def jobs(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT count(*) FROM jobs")).scalar_one())


def uploads(fake_cms: FakeCms) -> list[str]:
    return [url for url in page_requests(fake_cms) if "/Uploads/" in url]


def item_line(output: str, content_id: int) -> str:
    [line] = [
        line for line in output.splitlines() if f"`contentId: {content_id}`)" in line
    ]
    return line


SIZE = re.compile(
    r"(\d+ (?:pages?|slides?)), about ([\d,]+) tokens, (1 call|about \d+ calls)"
)
FIRST_SIZE = re.compile(
    r"_(\d+ (?:pages?|slides?)), about ([\d,]+) tokens: (1 call|about \d+ calls) to read"
)


def test_course_c_is_listed_by_week_with_states_and_the_sync_call(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    items = place(course_c(), first_content_id=6101, folder=6101)
    serve_course(fake_cms, [[], items])
    by_name = {item.fixture.name: item for item in items}
    lecture, grades, lab4 = (
        by_name["c_lecture1.pdf"],
        by_name["c_grades.xlsx"],
        by_name["c_lab4.zip"],
    )
    broken = by_name["c_lab1.pdf"]
    fake_cms.pages[broken.url] = Page(body=b"not a PDF at all")
    tools = server(fake_cms, engine, store)
    for item in (lecture, grades, lab4, broken):
        call(tools, "read_file", contentId=item.content_id, **COURSE)
    run_remaining_jobs(engine, store)
    slow = by_name["c_lecture7.pptx"]
    call(
        server(fake_cms, engine, store, worker=False),
        "read_file",
        contentId=slow.content_id,
        **COURSE,
    )
    queued = jobs(engine)
    fake_cms.requests.clear()

    output = ok(call(server(fake_cms, engine, store), "outline", **COURSE))

    assert output.startswith(
        "## Outline of CSEN 401 \N{EN DASH} Example Programming Lab "
        "(`courseId: 2617`) in Winter 2026 (`seasonId: 70`, current)\n\n"
        "### Week 2026-11-30\n\n"
        "- **1. Lecture 9 slides** (Lecture slides, PDF, `contentId: 5001`): "
        "not downloaded\n"
    )
    week = output.split("### Week 2026-11-23\n\n")[1].split("\n\n")[0]
    week_ids = re.findall(r"`contentId: (\d+)`", week)
    assert week_ids == [str(item.content_id) for item in items] + ["4990"]
    # The exact sizes are checked against read_file in a test below.
    assert re.fullmatch(
        r"- \*\*11\. Lecture 1 slides\*\* \(Lecture slides, PDF, `contentId: 6101`\): "
        r"ready, 40 pages, about [\d,]+ tokens, 1 call",
        item_line(output, lecture.content_id),
    )
    assert "ready, 4 pages, about " in item_line(output, grades.content_id)
    assert "ready, ZIP (its listing: 1 page, about " in item_line(
        output, lab4.content_id
    )
    assert item_line(output, broken.content_id).endswith(
        ": can't be read: The file is not a readable PDF."
    )
    assert item_line(output, slow.content_id).endswith(
        ": processing (still being read)"
    )
    assert item_line(output, by_name["c_lecture2.pdf"].content_id).endswith(
        ": not downloaded"
    )
    # 18 course C files and the page's 3 others (its video and its item without
    # a file are left out).
    assert (
        f"\n\n16 files are not downloaded yet. Download them with {SYNC}.\n\n"
        "21 files: 19 lecture slides, 1 project, 1 tutorial notes. 3 ready, "
        "1 being read, 1 can't be read, 16 not downloaded.\n\n"
    ) in output
    assert output.endswith(
        "Read a file by its contentId, for example "
        "`read_file(course=2617, season=70, contentId=6101)`; see its pages and "
        "their titles with `outline(course=2617, season=70, contentId=6101)`."
    )
    # Only the course pages were read: no file downloaded, no job queued.
    assert uploads(fake_cms) == []
    assert jobs(engine) == queued


@pytest.fixture
def skills_paused(engine: Engine) -> Iterator[None]:
    write_flag(engine, STUDY_SKILLS_PAUSED, True)
    yield
    write_flag(engine, STUDY_SKILLS_PAUSED, False)


@pytest.mark.parametrize("task", SKILLS)
def test_a_task_puts_only_its_rules_before_the_file_list(
    fake_cms: FakeCms, engine: Engine, store: FileStore, task: str
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})
    tools = server(fake_cms, engine, store)
    ok(call(tools, "read_file", contentId=5001, **COURSE))
    fake_cms.requests.clear()
    plain = ok(call(tools, "outline", **COURSE))
    requests = page_requests(fake_cms)
    fake_cms.requests.clear()

    output = ok(call(tools, "outline", task=task, **COURSE))

    if task == "grades":  # Weights instead of the list: test_grade_weights.py.
        assert output.startswith(f"{rules(task)}\n\n## Grade weights of ")
    else:
        assert output == f"{rules(task)}\n\n{plain}"
    assert page_requests(fake_cms) == requests
    file = ok(call(tools, "outline", contentId=5001, **COURSE))
    with_task = ok(call(tools, "outline", contentId=5001, task=task, **COURSE))
    assert with_task == f"{rules(task)}\n\n{file}"


@pytest.mark.parametrize(
    ("app", "mode"), [("ChatGPT", "on_request"), ("Google", "none")]
)
def test_the_rules_fit_the_students_app(
    fake_cms: FakeCms, engine: Engine, store: FileStore, app: str, mode: ImageMode
) -> None:
    serve(fake_cms, {})
    tools = server(fake_cms, engine, store, app=app)

    async def prompt() -> str:
        async with Client(tools) as client:
            result = await client.get_prompt("exam_prep", {"course": "CSEN 401"})
        content = result.messages[0].content
        assert content.type == "text"
        return content.text

    output = ok(call(tools, "outline", task="revision", **COURSE))

    assert output.startswith(rules("revision", mode))
    assert rules("revision", mode) in asyncio.run(prompt())


def test_an_unknown_task_gives_the_plain_outline(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})
    tools = server(fake_cms, engine, store)

    output = ok(call(tools, "outline", task="translate", **COURSE))

    assert output == ok(call(tools, "outline", **COURSE))


@pytest.mark.usefixtures("skills_paused")
def test_with_the_skills_switched_off_a_task_changes_nothing(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})
    tools = server(fake_cms, engine, store)

    output = ok(call(tools, "outline", task="revision", **COURSE))

    assert output == ok(call(tools, "outline", **COURSE))


@pytest.mark.usefixtures("skills_paused")
def test_with_the_skills_switched_off_the_prompts_have_their_old_steps(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    async def prompt(name: str, **arguments: str) -> str:
        async with Client(server(fake_cms, engine, store)) as client:
            result = await client.get_prompt(name, arguments)
        content = result.messages[0].content
        assert content.type == "text"
        return content.text

    old_steps = {
        "summarize_course": "Completeness rule",
        "exam_prep": "By topic, in the order of the files",
        "explain_file": "If part of the file couldn't be read",
        "quiz_me": "give the score",
    }
    for name, words in old_steps.items():
        file = {"file": "lecture 4"} if name in ("explain_file", "quiz_me") else {}
        text = asyncio.run(prompt(name, course="CSEN 401", **file))
        assert words in text
        assert "Rules for this task" not in text


def test_a_cached_course_outline_reads_no_cms_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})
    tools = server(fake_cms, engine, store, cache=MemoryCache())
    ok(call(tools, "read_file", contentId=5001, **COURSE))
    fake_cms.requests.clear()

    output = ok(call(tools, "outline", **COURSE))

    assert page_requests(fake_cms) == []
    assert item_line(output, 5001).endswith(": ready, 1 page, about 100 tokens, 1 call")
    assert "\n\n_Cached " in output


def test_the_outline_sizes_match_what_read_file_returns(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pages = [
        "\n".join(
            [f"Fake section {n + 1000}"]
            + [f"Fake fact {n * 100 + i}: lists, trees and heaps" for i in range(25)]
        )
        for n in range(1, 121)
    ]
    serve(fake_cms, {PDF_URL: make_pdf([FakePage(page) for page in pages])})
    tools = server(fake_cms, engine, store)

    first = ok(call(tools, "read_file", contentId=5001, **COURSE))
    calls = 1
    arguments: dict[str, object] = {"contentId": 5001, **COURSE}
    output = first
    while found := re.search(r'pages="(\d+-\d+)"\)`$', output):
        output = ok(call(tools, "read_file", **arguments, pages=found[1]))
        calls += 1
    course = ok(call(tools, "outline", **COURSE))
    file = ok(call(tools, "outline", contentId=5001, **COURSE))

    [read_size] = FIRST_SIZE.findall(first)
    assert read_size[2] == f"about {calls} calls"
    [course_size] = SIZE.findall(item_line(course, 5001))
    assert course_size == read_size
    assert FIRST_SIZE.findall(file) == [read_size]
    assert "- Page 1: Fake section 1001\n" in file
    assert "- Page 120: Fake section 1120\n" in file


def build_pdf() -> bytes:
    pages = [
        f"CSEN 401 Fake Lecture\nFake topic {n * 7}\nFake point {n * n}\nPage {n} of 6"
        for n in range(1, 6)
    ]
    # Page 6 adds one line to page 5: a build step.
    pages.append(pages[-1].replace("Page 5", "Fake extra\nPage 6"))
    pages.append("")
    return make_pdf([FakePage(page) for page in pages[:6]] + [FakePage("", image=True)])


def test_a_pdf_outline_has_a_line_per_page_with_build_steps_grouped(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: build_pdf()})
    tools = server(fake_cms, engine, store)
    ok(call(tools, "read_file", contentId=5001, **COURSE))
    run_remaining_jobs(engine, store)
    fake_cms.requests.clear()

    output = ok(call(tools, "outline", contentId=5001, **COURSE))

    assert output.startswith(
        "## 1. Lecture 9 slides (`contentId: 5001`)\n\n"
        "File `GIU_2617_70_9001_20261130120000.pdf` in CSEN 401 \N{EN DASH} "
        "Example Programming Lab (`courseId: 2617`, `seasonId: 70`)\n\n"
        "_7 pages, about "
    )
    # The line on every page is not a title: each page's first other line is.
    assert output.split("\n\n")[3].splitlines() == [
        "- Page 1: Fake topic 7",
        "- Page 2: Fake topic 14",
        "- Page 3: Fake topic 21",
        "- Page 4: Fake topic 28",
        "- Pages 5\N{EN DASH}6 (build steps): Fake topic 35",
        "- Page 7: _(no text)_ _(images, OCR)_",
    ]
    assert output.endswith(
        "Read it with `read_file(course=2617, season=70, contentId=5001)`, "
        "then the call each footer gives."
    )
    assert uploads(fake_cms) == []


def test_a_page_that_starts_with_a_table_is_named_by_its_header_cells(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    table = [["Drug", "Dose|day"], ["Fakolol", "5 mg"], ["Mockicin", "250 mg"]]
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Intro"), FakePage(table=table)])})
    tools = server(fake_cms, engine, store)
    ok(call(tools, "read_file", contentId=5001, **COURSE))

    output = ok(call(tools, "outline", contentId=5001, **COURSE))

    assert "\n- Page 1: Intro\n- Page 2: Drug, Dose|day" in output.replace("\\", "")


def test_slides_word_excel_text_and_image_outlines(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    def outline_of(ext: str, data: bytes) -> str:
        url = PDF_URL.replace(".pdf", f".{ext}")
        serve(fake_cms, {url: data}, swap=url)
        tools = server(fake_cms, engine, store)
        ok(call(tools, "read_file", contentId=5001, **COURSE))
        run_remaining_jobs(engine, store)
        return ok(call(tools, "outline", contentId=5001, **COURSE))

    pptx = outline_of(
        "pptx",
        make_pptx(
            [
                FakeSlide("Fake heaps", ["A fake bullet"], notes="Fake note"),
                FakeSlide("Fake trees", ["Another fake bullet"]),
            ]
        ),
    )
    assert "_2 slides, about 200 tokens: 1 call to read it all._" in pptx
    assert "- Slide 1: Fake heaps\n- Slide 2: Fake trees" in pptx

    docx = outline_of("docx", make_docx(["Fake opening paragraph.", "More text."]))
    assert "- Page 1: Fake opening paragraph.\n" in docx

    rows = [["Name", "Mark"]] + [[f"Fake student {n}", str(n)] for n in range(3)]
    xlsx = outline_of(
        "xlsx", make_xlsx([FakeSheet("Marks", rows), FakeSheet("Notes", [["x"]])])
    )
    assert "- Page 1: Sheet Marks, rows 1\N{EN DASH}3\n" in xlsx
    assert "- Page 2: Sheet Notes" in xlsx

    txt = outline_of("txt", b"Fake plain notes\nSecond line")
    assert "- Page 1: `GIU_2617_70_9001_20261130120000.txt`\n" in txt

    png = outline_of("png", text_image_file("FAKE IMAGE TEXT", "png"))
    assert "- Page 1: `GIU_2617_70_9001_20261130120000.png`" in png


def test_a_file_with_ocr_pending_is_outlined_in_part(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [
            FakePage("Fake typed heading\nFake typed point"),
            FakePage("Fake scanned exam question", scanned=True),
            FakePage("Fake answer heading\nFake typed answer"),
            FakePage("Fake scanned answer", scanned=True),
        ]
    )
    serve(fake_cms, {PDF_URL: pdf})
    tools = server(fake_cms, engine, store, ocr=False)
    ok(call(tools, "read_file", contentId=5001, **COURSE))

    course = ok(call(tools, "outline", **COURSE))
    file = ok(call(tools, "outline", contentId=5001, **COURSE))

    assert item_line(course, 5001).endswith(
        ": processing (2 pages still waiting for OCR)"
    )
    assert file.split("\n\n")[3].splitlines() == [
        "- Page 1: Fake typed heading",
        "- Page 3: Fake answer heading",
        "- Pages 2, 4: _(OCR pending)_",
    ]
    assert (
        "_Still being read: pages 2, 4 are waiting for OCR. Call "
        "`outline(course=2617, season=70, contentId=5001)` again later for their "
        "titles._"
    ) in file

    run_remaining_jobs(engine, store)
    file = ok(call(tools, "outline", contentId=5001, **COURSE))
    assert "pending" not in file and "Still being read" not in file
    assert "- Page 2: Fake scanned exam question _(images, OCR)_\n" in file


def test_outlines_name_the_pages_ocr_did_not_reach(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf(
        [
            FakePage("Fake typed heading"),
            FakePage("Fake scanned exam question", scanned=True),
        ]
    )
    # Stored: the generated scans are raw pixels, which compress too well to be read.
    archive = make_zip([("lab5/scan.pdf", pdf)], ZIP_STORED)
    serve(fake_cms, {PDF_URL: pdf, ZIP_URL: archive})
    tools = server(fake_cms, engine, store, ocr=False)
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}
    for content_id in (5001, 5002):
        ok(call(tools, "read_file", contentId=content_id, **COURSE))
        assert run_one(engine, "worker-a", handlers)

    course = ok(call(tools, "outline", **COURSE))
    file = ok(call(tools, "outline", contentId=5001, **COURSE))
    listing = ok(call(tools, "outline", contentId=5002, **COURSE))

    limit = "OCR reached the 5-minute limit for this file"
    assert item_line(course, 5001).endswith(f"; page 2 not read ({limit})")
    assert f"- Page 1: Fake typed heading\n- Page 2: _(not read, {limit})_" in file
    assert f": 2 pages; page 2 not read ({limit})\n" in listing + "\n"


def test_a_zip_outline_lists_its_files_and_an_inner_file_has_its_pages(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    inner = make_pdf([FakePage("Fake solution"), FakePage("Fake tests")])
    serve(
        fake_cms,
        {
            ZIP_URL: make_zip(
                [("lab5/solution.pdf", inner), ("lab5/run.exe", b"\x00\x01")]
            )
        },
    )
    tools = server(fake_cms, engine, store)
    ok(call(tools, "read_file", contentId=5002, **COURSE))

    listing = ok(call(tools, "outline", contentId=5002, **COURSE))
    solution = ok(
        call(tools, "outline", contentId=5002, inner_path="lab5/solution.pdf", **COURSE)
    )
    missing = call(tools, "outline", contentId=5002, inner_path="x.pdf", **COURSE)

    assert "_ZIP with 2 files, 1 of them readable._" in listing
    assert '- `inner_path: "lab5/solution.pdf"` (PDF, ' in listing
    assert "): 2 pages\n" in listing
    assert '- `inner_path: "lab5/run.exe"` (EXE, 2 B): unsupported file type' in listing
    assert (
        '`outline(course=2617, season=70, contentId=5002, inner_path="lab5/solution.pdf")`'
        in listing
    )
    assert solution.startswith(
        '## 2. Project spec (`contentId: 5002`, `inner_path: "lab5/solution.pdf"`)'
    )
    assert "- Page 1: Fake solution\n- Page 2: Fake tests" in solution
    assert missing.is_error
    assert "**Error `not_found`:** No readable file" in result_text(missing)


def test_a_zip_listing_names_its_files_with_ocr_pending(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    photo = text_image_file("FAKE BOARD PHOTO", "png")
    typed = make_pdf([FakePage("Fake typed sheet")])
    serve(
        fake_cms,
        {ZIP_URL: make_zip([("lab5/board.png", photo), ("lab5/typed.pdf", typed)])},
    )
    tools = server(fake_cms, engine, store)
    ok(call(tools, "read_file", contentId=5002, **COURSE))

    listing = ok(call(tools, "outline", contentId=5002, **COURSE))

    assert "): 1 page, OCR pending\n" in listing
    assert "): 1 page\n" in listing


def test_an_archive_file_outline_by_archive_id(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})
    archive_id = add_archive_file(
        engine,
        "CSEN 401/Exams/final 2025.pdf",
        ["Fake question 1\nfake detail", "Fake question 2"],
    )

    output = ok(call(server(fake_cms, engine, store), "outline", archiveId=archive_id))

    assert f"## final 2025.pdf (`archiveId: {archive_id}`)" in output
    assert "- Page 1: Fake question 1\n- Page 2: Fake question 2" in output
    assert f"`read_file(archiveId={archive_id})`" in output
    assert uploads(fake_cms) == []


def test_a_file_not_downloaded_or_still_processing_says_so(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})

    missing = ok(
        call(server(fake_cms, engine, store), "outline", contentId=5001, **COURSE)
    )
    assert missing.endswith(
        "_Not downloaded yet: `read_file(course=2617, season=70, contentId=5001)` "
        f"downloads and reads it, and {SYNC} downloads every file of the course._"
    )
    assert uploads(fake_cms) == []
    assert jobs(engine) == 0

    slow = server(fake_cms, engine, store, worker=False)
    call(slow, "read_file", contentId=5001, **COURSE)
    processing = ok(call(slow, "outline", contentId=5001, **COURSE))
    assert "_Still being read (a long or scanned file can take a few minutes): " in (
        processing
    )
    assert "`outline(course=2617, season=70, contentId=5001)` again later._" in (
        processing
    )


def test_a_failed_file_is_unsupported(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: b"not a PDF at all"})
    tools = server(fake_cms, engine, store)
    call(tools, "read_file", contentId=5001, **COURSE)

    result = call(tools, "outline", contentId=5001, **COURSE)

    assert result.is_error
    assert "**Error `unsupported`:**" in result_text(result)


def test_a_video_outline_is_its_link(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})

    output = ok(
        call(server(fake_cms, engine, store), "outline", contentId=5003, **COURSE)
    )

    assert "Video (link only): " in output
    assert uploads(fake_cms) == []


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "Give a course for its outline, or a file"),
        ({"inner_path": "a.pdf", **COURSE}, "inner_path names a file inside a ZIP"),
        ({"contentId": 5001}, "Give the file's course too"),
        ({"contentId": 9999, **COURSE}, "Content 9999 is not on the course page"),
        ({"course": 99999}, "99999"),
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

    result = call(server(fake_cms, engine, store), "outline", **arguments)

    assert result.is_error
    assert "**Error `not_found`:** " in result_text(result)
    assert message in result_text(result)


def test_a_server_without_a_file_reader_says_reading_is_not_set_up(
    fake_cms: FakeCms,
) -> None:
    result = call(dev_server(fake_cms), "outline", **COURSE)

    assert result.is_error
    assert result_text(result).endswith(
        "**Error `unsupported`:** Reading files isn't set up on this server."
    )
    assert page_requests(fake_cms) == []
