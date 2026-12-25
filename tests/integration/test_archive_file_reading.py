"""`read_file` and `view_page` on student archive files (T082): an `archiveId` from
a `search_archive` hit names the file, with the same chunking, page markers and
on-demand rendering as a CMS file, and the output starts with the archive label and
the year or semester. Only the files `search_archive` would show the student can be
read (T081 Q1); hidden duplicates (T080) are not found. Every file is synthetic."""

import base64
import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from archive_rows import add_archive_file
from fake_cms import FakeCms, Page
from file_reading import FakeClock, reader
from generated_files import FakePage, make_pdf
from mcp.types import CallToolResult, ImageContent, TextContent
from sqlalchemy import Engine, insert, select, text
from tool_harness import HTML, call, dev_server, fixture, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.archive.importer import run_import
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.archive import archive_entries
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools.files import NAME_ONE_FILE

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

LABEL = "_student archive, may be outdated_ \N{EM DASH} "
DOT = " \N{MIDDLE DOT} "
ARCHIVE_MAP = """\
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
"""


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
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
    fake_cms: FakeCms, engine: Engine, store: FileStore, courses: str = "normal"
) -> GiuServer:
    """A server for a student whose all-courses page is fixture `courses`."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture(courses, page="all_courses"), headers=HTML
    )
    return dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        archive_search=ArchiveSearch(engine),
    )


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


def not_found(result: CallToolResult) -> str:
    assert result.is_error
    message = result_text(result)
    assert "**Error `not_found`:** " in message, message
    return message


def test_after_a_hit_the_file_is_read_in_labelled_chunks_with_page_markers(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    def filler(page: int) -> str:
        return " ".join(f"fake detail {page * 1000 + n}" for n in range(150))

    add_archive_file(
        engine,
        "CSEN 401/Exams/final 2025.pdf",
        [f"Fake question {n + 100}\n{filler(n)}" for n in range(1, 25)]
        + ["Fake heap invariant"],
        semester="Spring 2025",
    )
    tools = server(fake_cms, engine, store)
    hit = ok(call(tools, "search_archive", query="heap invariant"))
    [archive_id] = re.findall(r"`archiveId: (\d+)`", hit)

    first = ok(call(tools, "read_file", archiveId=int(archive_id)))
    [start] = re.findall(
        rf'`read_file\(archiveId={archive_id}, pages="(\d+)-25"\)`$', first
    )
    rest = ok(call(tools, "read_file", archiveId=int(archive_id), pages=f"{start}-25"))

    for reply in (first, rest):
        assert reply.startswith(
            f"{LABEL}Spring 2025\n\n"
            f"## final 2025.pdf (`archiveId: {archive_id}`)\n\n"
            f"CSEN 401{DOT}exam. _Prefer the CMS when it has the same material._\n\n"
        )
    assert "_25 pages, about " in first and "about 2 calls to read it all._" in first
    assert "### Page 1\n\nFake question 101\n" in first
    assert f"### Page {start}\n" not in first
    assert first.endswith(
        f"Read pages 1\N{EN DASH}{int(start) - 1} of 25 "
        f"({100 * (int(start) - 1) // 25}%). Not the end of the file. "
        "The pages after this may have images too. Next: "
        f'`read_file(archiveId={archive_id}, pages="{start}-25")`'
    )
    assert f"### Page {start}\n" in rest
    assert "### Page 25\n\nFake heap invariant" in rest
    assert rest.endswith(
        f"Read pages {start}\N{EN DASH}25 of 25. End of file: all 25 pages read."
    )
    # An archive file is already stored: nothing is downloaded from the CMS.
    assert not [url for url in page_requests(fake_cms) if "/Uploads/" in url]


def test_thesis_material_without_a_semester_is_labelled_semester_unknown(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    archive_id = add_archive_file(
        engine,
        "Theses/graph colouring.docx",
        ["Fake thesis text"],
        course_code=None,
        kind="thesis",
        semester=None,
    )

    # Thesis material is for every student, even one with no courses.
    tools = server(fake_cms, engine, store, "empty")
    reply = ok(call(tools, "read_file", archiveId=archive_id))

    assert reply.startswith(
        f"{LABEL}semester unknown\n\n"
        f"## graph colouring.docx (`archiveId: {archive_id}`)\n\nthesis. "
    )
    assert "### Page 1\n\nFake thesis text" in reply
    assert reply.endswith("End of file: all 1 page read.")


def test_a_page_of_an_archive_pdf_is_drawn_on_demand_as_a_png(
    fake_cms: FakeCms, engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    folder = tmp_path / "archive"
    (folder / "CSEN 401 Exams").mkdir(parents=True)
    (folder / "CSEN 401 Exams" / "midterm.pdf").write_bytes(
        make_pdf([FakePage("Fake question"), FakePage("Fake diagram", image=True)])
    )
    (folder / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    run_import(folder, engine=engine, store=store, max_bytes=10**9)
    with engine.connect() as connection:
        archive_id, file_id = connection.execute(
            select(archive_entries.c.id, archive_entries.c.file_id)
        ).one()
    tools = server(fake_cms, engine, store)

    # The worker extracts the file while view_page waits, then draws page 2 only.
    result = call(tools, "view_page", archiveId=archive_id, page=2)

    assert not result.is_error, result_text(result)
    label, image = result.content
    assert isinstance(label, TextContent) and isinstance(image, ImageContent)
    assert label.text == (
        f"{LABEL}Spring 2025{DOT}**midterm.pdf**{DOT}page 2 (`archiveId: {archive_id}`)"
    )
    assert image.mime_type == "image/png"
    png = base64.b64decode(image.data)
    assert png.startswith(b"\x89PNG") and png == store.read(f"pages/{file_id}/2.png")
    with engine.connect() as connection:
        renders = connection.execute(
            select(jobs.c.payload).where(jobs.c.kind == "render")
        ).scalars()
        assert list(renders) == [{"inner_path": "", "page_no": 2}]
    read = ok(call(tools, "read_file", archiveId=archive_id))
    assert f"`view_page(archiveId={archive_id}, page=2)`" in read


def test_a_file_the_student_may_not_see_or_a_hidden_duplicate_is_not_found(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    own = add_archive_file(engine, "x/csen401.pdf", ["Fake exam"])
    nobodys = add_archive_file(
        engine, "x/elct999.pdf", ["Fake"], course_code="ELCT 999"
    )
    duplicate = add_archive_file(engine, "x/copy.pdf", ["Fake copy"])
    with engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url="/Uploads/70/2617/1/copy.pdf",
                course_id=2617,
                season_id=70,
                week_id=1,
                ext="pdf",
                size_bytes=100,
                sha256=hashlib.sha256(b"x/copy.pdf").hexdigest(),
                status="ready",
                original_path="originals/cms",
                source="cms",
            )
        )
    # The student's own course file is readable; `server` serves the course list.
    ok(call(server(fake_cms, engine, store), "read_file", archiveId=own))
    hidden = [
        ("normal", nobodys),
        ("normal", duplicate),
        ("normal", 9999),
        # CSEN 401 is not on this student's course list.
        ("edge", own),
    ]

    for courses, archive_id in hidden:
        tools = server(fake_cms, engine, store, courses)
        for tool, arguments in [
            ("read_file", {}),
            ("view_page", {"page": 1}),
        ]:
            message = not_found(call(tools, tool, archiveId=archive_id, **arguments))
            assert message.endswith(
                f"There is no student archive file {archive_id} you can read. Find "
                "archive files and their archiveIds with `search_archive`."
            )
            assert "Fake" not in message


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"archiveId": 1, "contentId": 5001}, NAME_ONE_FILE),
        ({"archiveId": 1, "url": "/Uploads/70/2617/1/a.pdf"}, NAME_ONE_FILE),
        ({}, NAME_ONE_FILE),
        ({"archiveId": 1, "course": 2617}, "without course and season"),
        ({"archiveId": 0}, "archiveId must be a number such as 42"),
    ],
)
def test_exactly_one_way_to_name_the_file(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    arguments: dict[str, object],
    message: str,
) -> None:
    add_archive_file(engine, "x/csen401.pdf", ["Fake exam"])
    tools = server(fake_cms, engine, store)

    for tool, extra in [("read_file", {}), ("view_page", {"page": 1})]:
        assert message in not_found(call(tools, tool, **arguments, **extra))
