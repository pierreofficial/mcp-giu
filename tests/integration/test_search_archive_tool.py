"""`search_archive` (T081) on Postgres: the student archive's pages, ranked, each
hit labelled "student archive, may be outdated" with its archiveId, 10 per page,
and never mixed into `search` (T081 Q3). Visibility is in test_archive_isolation."""

import asyncio
import hashlib
from collections.abc import Iterator

import pytest
from archive_rows import add_archive_file
from fake_cms import FakeCms, Page
from mcp.client import Client
from mcp.types import CallToolResult
from sqlalchemy import Engine, insert, text
from tool_harness import HTML, call, dev_server, fixture
from tool_harness import text as result_text

from giu_cms_mcp.dev import DEV_CACHE_USER_ID
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.search import SearchIndex
from giu_cms_mcp.tools.search_archive import ARCHIVE_LABEL

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

DOT = " \N{MIDDLE DOT} "
DASH = " \N{EM DASH} "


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
def cms(fake_cms: FakeCms) -> FakeCms:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    return fake_cms


def search_archive(cms: FakeCms, engine: Engine, **arguments: object) -> str:
    server = dev_server(cms, archive_search=ArchiveSearch(engine))
    result = call(server, "search_archive", **arguments)
    assert not result.is_error, result_text(result)
    return result_text(result)


def error(result: CallToolResult) -> str:
    assert result.is_error
    return result_text(result)


def test_a_hit_says_what_it_is_that_it_may_be_outdated_and_its_archive_id(
    cms: FakeCms, engine: Engine
) -> None:
    add_archive_file(engine, "CSEN 401/notes.pdf", ["Nothing about it here"])
    archive_id = add_archive_file(
        engine,
        "CSEN 401/Exams/final 2025.pdf",
        ["Question one", "Prove that the heap invariant holds"],
        semester="Spring 2025",
    )

    reply = search_archive(cms, engine, query="heap invariant")

    assert reply == (
        "## Student archive results for `heap invariant`\n\n"
        "_Searched the student archive for your CMS courses (any season) and "
        f'thesis and internship material. Every hit is labelled "{ARCHIVE_LABEL}": '
        "prefer the CMS._\n\n"
        f"- **final 2025.pdf**{DOT}CSEN 401{DOT}exam{DOT}Spring 2025{DOT}page 2"
        f"{DASH}_student archive, may be outdated_{DASH}`archiveId: {archive_id}`\n"
        "  > Prove that the **heap invariant** holds\n\n"
        "---\nShowing hit 1 of 1. End of results."
    )


def test_every_hit_has_the_label_and_a_year_or_semester(
    cms: FakeCms, engine: Engine
) -> None:
    add_archive_file(engine, "CSEN 301/quiz.pdf", ["graph colouring"], kind="quiz")
    add_archive_file(
        engine, "CSEN 301/old.pdf", ["graph colouring again"], semester=None
    )
    add_archive_file(
        engine,
        "Theses/colouring.docx",
        ["graph colouring thesis"],
        course_code=None,
        kind="thesis",
        semester="2024",
    )

    reply = search_archive(cms, engine, query="colouring")

    hits = [line for line in reply.splitlines() if line.startswith("- ")]
    assert len(hits) == 3
    assert all(f"_{ARCHIVE_LABEL}_" in hit for hit in hits)
    assert any(f"{DOT}quiz{DOT}Spring 2025{DOT}" in hit for hit in hits)
    assert any(f"{DOT}exam{DOT}semester unknown{DOT}" in hit for hit in hits)
    assert any(f"**colouring.docx**{DOT}thesis{DOT}2024{DOT}" in hit for hit in hits)


def test_a_slide_in_an_archive_inside_a_zip_says_where_it_is(
    cms: FakeCms, engine: Engine
) -> None:
    add_archive_file(
        engine,
        "CSEN 401/lectures.zip",
        ["Recursion trees", "Master theorem"],
        kind="course_material",
        semester=None,
        inner_path="week 3/lecture.pptx",
    )

    reply = search_archive(cms, engine, query="master theorem")

    assert (
        f'- **lectures.zip**{DOT}`inner_path: "week 3/lecture.pptx"`{DOT}CSEN 401'
        f"{DOT}course material{DOT}semester unknown{DOT}slide 2{DASH}"
    ) in reply


def test_kind_keeps_one_kind_including_thesis_and_internship(
    cms: FakeCms, engine: Engine
) -> None:
    add_archive_file(engine, "CSEN 401/exam.pdf", ["dynamic programming"])
    add_archive_file(engine, "CSEN 401/quiz.pdf", ["dynamic programming"], kind="quiz")
    add_archive_file(
        engine,
        "Theses/dp.pdf",
        ["dynamic programming"],
        course_code=None,
        kind="thesis",
    )
    add_archive_file(
        engine,
        "Internships/report.pdf",
        ["dynamic programming"],
        course_code=None,
        kind="internship",
    )

    quizzes = search_archive(cms, engine, query="dynamic", kind="quiz")
    theses = search_archive(cms, engine, query="dynamic", kind="thesis")
    internships = search_archive(cms, engine, query="dynamic", kind="Internship")

    assert "_Only quiz files._" in quizzes
    assert "**quiz.pdf**" in quizzes and "**exam.pdf**" not in quizzes
    assert "**dp.pdf**" in theses and "hit 1 of 1." in theses
    assert "**report.pdf**" in internships and "hit 1 of 1." in internships


def test_ten_hits_a_page_with_the_call_for_the_next_ones(
    cms: FakeCms, engine: Engine
) -> None:
    for number in range(12):
        add_archive_file(engine, f"CSEN 401/exam {number:02}.pdf", ["sorting"])

    first = search_archive(cms, engine, query="sorting", kind="exam")
    second = search_archive(cms, engine, query="sorting", kind="exam", offset=10)

    assert first.count("\n- ") == 10
    assert first.endswith(
        "Showing hits 1\N{EN DASH}10 of 12. Next: "
        '`search_archive(query="sorting", kind="exam", offset=10)`'
    )
    assert second.count("\n- ") == 2
    assert second.endswith("Showing hits 11\N{EN DASH}12 of 12. End of results.")
    hits = [line for line in (first + second).splitlines() if line.startswith("- ")]
    assert len({hit.split("**")[1] for hit in hits}) == 12


def test_course_keeps_that_courses_files_and_the_next_call_keeps_its_id(
    cms: FakeCms, engine: Engine
) -> None:
    for number in range(11):
        add_archive_file(engine, f"CSEN 401/exam {number:02}.pdf", ["recursion"])
    add_archive_file(engine, "CSEN 301/exam.pdf", ["recursion"], course_code="CSEN 301")
    add_archive_file(
        engine,
        "Theses/recursion.pdf",
        ["recursion"],
        course_code=None,
        kind="thesis",
    )

    reply = search_archive(cms, engine, query="recursion", course="CSEN401")

    assert (
        "_Only course CSEN 401 \N{EN DASH} Example Programming Lab "
        "(`courseId: 2617`), any year._"
    ) in reply
    assert "CSEN 301" not in reply and "thesis" not in reply.split("_\n\n- ")[1]
    assert reply.endswith(
        'Next: `search_archive(query="recursion", course=2617, offset=10)`'
    )


def test_an_ambiguous_course_lists_the_candidates(cms: FakeCms, engine: Engine) -> None:
    add_archive_file(engine, "CSEN 401/exam.pdf", ["recursion"])
    server = dev_server(cms, archive_search=ArchiveSearch(engine))

    reply = error(call(server, "search_archive", query="recursion", course="CSEN"))

    assert "matches 3 courses" in reply


def test_bad_arguments_and_no_hits(cms: FakeCms, engine: Engine) -> None:
    server = dev_server(cms, archive_search=ArchiveSearch(engine))
    add_archive_file(engine, "CSEN 401/exam.pdf", ["recursion"])

    bad_kind = error(call(server, "search_archive", query="x", kind="slides"))
    thesis_course = error(
        call(server, "search_archive", query="x", course=2617, kind="thesis")
    )
    past_end = error(call(server, "search_archive", query="recursion", offset=10))
    none = search_archive(cms, engine, query="nowhere", kind="notes")

    assert "kind must be one of: exam, quiz, notes, course_material" in bad_kind
    assert "call again without course" in thesis_course
    assert "offset 10 is past the end: 1 hit match" in past_end
    assert "No notes results in the student archive." in none


def test_without_a_database_the_archive_is_unsupported(cms: FakeCms) -> None:
    reply = error(call(dev_server(cms), "search_archive", query="recursion"))

    assert "this server has no database" in reply


def test_an_archive_file_identical_to_a_cms_file_is_not_returned(
    cms: FakeCms, engine: Engine
) -> None:
    add_archive_file(engine, "CSEN 401/copy.pdf", ["duplicated lecture"])
    add_archive_file(engine, "CSEN 401/own.pdf", ["duplicated lecture"])
    with engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url="/Uploads/70/2617/1/copy.pdf",
                course_id=2617,
                season_id=70,
                week_id=1,
                ext="pdf",
                size_bytes=100,
                sha256=hashlib.sha256(b"CSEN 401/copy.pdf").hexdigest(),
                status="ready",
                original_path="originals/cms",
                source="cms",
            )
        )

    reply = search_archive(cms, engine, query="duplicated")

    assert "**own.pdf**" in reply
    assert "copy.pdf" not in reply
    assert "hit 1 of 1." in reply


def test_search_never_returns_archive_pages(cms: FakeCms, engine: Engine) -> None:
    add_archive_file(engine, "CSEN 401/exam.pdf", ["polymorphism question"])
    index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    server = dev_server(cms, search_index=index, archive_search=ArchiveSearch(engine))

    cms_reply = result_text(call(server, "search", query="polymorphism"))
    archive_reply = search_archive(cms, engine, query="polymorphism")

    assert "exam.pdf" not in cms_reply and "archiveId" not in cms_reply
    assert "**exam.pdf**" in archive_reply


def test_the_description_says_to_prefer_the_cms(cms: FakeCms) -> None:
    async def run() -> str:
        async with Client(dev_server(cms)) as client:
            tools = await client.list_tools()
        [tool] = [tool for tool in tools.tools if tool.name == "search_archive"]
        return " ".join((tool.description or "").split())

    description = asyncio.run(run())

    assert "prefer the CMS" in description
    assert "mainly for past exams and quizzes" in description
    assert "never in search results" in description
