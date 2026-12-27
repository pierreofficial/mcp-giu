"""`search` (T044) on Postgres: the user's documents and the pages of the files they
may read, ranked, with where each hit is and the call that opens it."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fake_cms import FakeCms, Page
from file_reading import (
    COURSE,
    PDF_URL,
    PPTX_URL,
    ZIP_URL,
    FakeClock,
    reader,
    serve,
)
from generated_files import FakePage, FakeSlide, make_pdf, make_pptx, make_zip
from mcp.types import CallToolResult
from sqlalchemy import Engine, insert, text
from tool_harness import HTML, MemoryCache, call, dev_server, fixture
from tool_harness import text as result_text

from giu_cms_mcp.dev import DEV_CACHE_USER_ID
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.access import FileAccess, FileLink
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.search import SearchDoc, SearchIndex
from giu_cms_mcp.store.vault import users
from giu_cms_mcp.store.volume import FileStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
SCOPE = "course:2617:70:"
COURSE_LINE = (
    "CSEN 401 \N{EN DASH} Example Programming Lab (`courseId: 2617`, `seasonId: 70`)"
)
DOT = " \N{MIDDLE DOT} "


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


def add_user(engine: Engine) -> str:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
    return str(user_id)


def add_file_page(engine: Engine, url: str, page_text: str) -> None:
    with engine.begin() as connection:
        file_id = connection.execute(
            insert(files)
            .values(
                url=url,
                course_id=2617,
                season_id=70,
                week_id=1,
                ext=url.rsplit(".", 1)[-1],
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake",
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(file_pages).values(
                file_id=file_id, inner_path="", page_no=1, text=page_text
            )
        )


def item(content_id: int, title: str, body: str = "", course: int = 2617) -> SearchDoc:
    return SearchDoc(
        key=f"course:{course}:70:item:{content_id}",
        kind="item",
        title=title,
        body=body,
        ref={"courseId": course, "seasonId": 70, "contentId": content_id},
    )


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


def test_a_file_page_hit_says_where_it_is_and_how_to_open_it(
    fake_cms: FakeCms, engine: Engine, tmp_path: Path
) -> None:
    pdf = make_pdf(
        [FakePage("Graphs"), FakePage("Dijkstra's algorithm finds shortest paths.")]
    )
    serve(fake_cms, {PDF_URL: pdf})
    store = FileStore(tmp_path / "files")
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID),
    )
    call(server, "get_course", **COURSE)
    before = ok(call(server, "search", query="dijkstra"))
    assert "No results in what has been read so far." in before

    ok(call(server, "read_file", contentId=5001, **COURSE))
    result = call(server, "search", query="dijkstra shortest")

    assert ok(result) == (
        "## Search results for `dijkstra shortest`\n\n"
        "_Searched what has been read so far: 1 course page (CSEN 401), 0 "
        "notifications and the text of 1 file. Other courses, seasons and files "
        "are not searched until they are opened._\n\n"
        "### 1. Lecture 9 slides\n\n"
        "Page 2 of `GIU_2617_70_9001_20261130120000.pdf`"
        f"{DOT}{COURSE_LINE}{DOT}Week 2026-11-30{DOT}`contentId: 5001`\n\n"
        "> **Dijkstra**'s algorithm finds **shortest** paths\n\n"
        "Open: `read_file(course=2617, season=70, contentId=5001, pages=2)`\n\n"
        "---\nShowing hit 1 of 1. End of results."
    )


def test_course_page_hits_rank_a_title_match_first(
    fake_cms: FakeCms, engine: Engine
) -> None:
    serve(fake_cms, {})
    server = dev_server(
        fake_cms, search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    )
    call(server, "get_course", **COURSE)

    output = ok(call(server, "search", query="project"))

    assert output.index("### 1. Project spec") < output.index(
        "### 2. Project submission"
    )
    assert (
        f"Course item{DOT}{COURSE_LINE}{DOT}Week 2026-11-30{DOT}`contentId: 5002`"
        in output
    )
    assert "Open: `read_file(course=2617, season=70, contentId=5002)`" in output
    announcement = ok(call(server, "search", query='"lab 5"'))
    assert "> **Lab 5** moved to Tuesday" in announcement
    assert "Open: `get_course(course=2617, season=70)`" in announcement


def test_a_notification_read_from_the_feed_is_found(
    fake_cms: FakeCms, engine: Engine
) -> None:
    fake_cms.pages[NOTIFICATIONS_PATH] = Page(
        body=fixture("normal", page="notifications"), headers=HTML
    )
    server = dev_server(
        fake_cms, search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    )
    call(server, "get_notifications")

    output = ok(call(server, "search", query='"lab 25 manual"'))

    assert "### 1. Lab 25 manual\n\nNotification" in output
    assert "`notificationId: 50125`" in output
    assert "Open: `get_notification(id=50125)`" in output
    assert output.endswith("Showing hit 1 of 1. End of results.")


def test_a_file_the_user_cannot_read_never_appears(engine: Engine) -> None:
    a, b = add_user(engine), add_user(engine)
    add_file_page(engine, PDF_URL, "Shortest paths with Dijkstra.")
    add_file_page(engine, ZIP_URL, "Shortest paths, imported from an archive only.")
    FileAccess(engine).record(a, [FileLink(PDF_URL, 5001, 2617, 70, "2026-11-30")])
    index = SearchIndex(engine)
    index.add(b, [item(7, "Shortest paths quiz")])

    mine = index.search(a, "shortest paths")
    theirs = index.search(b, "shortest paths")

    assert [(h.kind, h.file_name, h.content_id) for h in mine.hits] == [
        ("file", "GIU_2617_70_9001_20261130120000.pdf", 5001)
    ]
    assert mine.total == 1
    assert mine.coverage.files == 1
    assert [(h.kind, h.title) for h in theirs.hits] == [("item", "Shortest paths quiz")]
    assert theirs.coverage.files == 0


def test_hits_come_10_at_a_time_with_the_call_for_the_next(
    fake_cms: FakeCms, engine: Engine
) -> None:
    serve(fake_cms, {})
    index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    index.add(str(DEV_CACHE_USER_ID), [item(n, f"Quiz {n}") for n in range(1, 13)])
    server = dev_server(fake_cms, search_index=index)

    first = ok(call(server, "search", query="quiz"))
    second = ok(call(server, "search", query="quiz", offset=10))
    past = call(server, "search", query="quiz", offset=12)

    assert first.count("\n### ") == 10
    assert "### 10. " in first and "### 11. " not in first
    assert first.endswith(
        "---\nShowing hits 1\N{EN DASH}10 of 12. "
        'Next: `search(query="quiz", offset=10)`'
    )
    assert second.count("\n### ") == 2
    assert "### 11. " in second and "### 12. " in second
    assert second.endswith("---\nShowing hits 11\N{EN DASH}12 of 12. End of results.")
    titles = {
        line.split(". ", 1)[1]
        for line in (first + second).splitlines()
        if line.startswith("### ")
    }
    assert titles == {f"Quiz {n}" for n in range(1, 13)}
    assert past.is_error
    assert "offset 12 is past the end: 12 hits match" in result_text(past)


def test_course_keeps_one_courses_hits_in_any_season(
    fake_cms: FakeCms, engine: Engine
) -> None:
    serve(fake_cms, {})
    index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    user = str(DEV_CACHE_USER_ID)
    index.add(user, [item(1, "Lab manual"), item(2, "Lab manual", course=2618)])
    index.add(
        user,
        [
            SearchDoc(
                "course:2617:7:item:3",
                "item",
                "Old lab manual",
                "",
                {"courseId": 2617, "seasonId": 7, "contentId": 3},
            )
        ],
    )
    server = dev_server(fake_cms, search_index=index)

    output = ok(call(server, "search", query="manual", course="CSEN 401"))

    assert "_Only course CSEN 401" in output
    assert "`contentId: 1`" in output and "`contentId: 3`" in output
    assert "`contentId: 2`" not in output
    assert output.endswith("Showing hits 1\N{EN DASH}2 of 2. End of results."), output


# Files not read yet (P10 R8, T086) ---------------------------------------------

UNREAD = (
    "**Incomplete results:** 2 files in this course are not read yet: 2. Project "
    "spec (`contentId: 5002`), 1. Tutorial 8 (`contentId: 4990`). Read them with "
    "`read_file` or run `sync(course=2617, season=70, include_files=true)`."
)


def reading_server(
    fake_cms: FakeCms, engine: Engine, tmp_path: Path, cache: MemoryCache | None
) -> GiuServer:
    store = FileStore(tmp_path / "files")
    return dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID),
        cache=cache,
    )


def test_a_course_with_files_not_read_yet_says_results_may_be_incomplete(
    fake_cms: FakeCms, engine: Engine, tmp_path: Path
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Dijkstra's algorithm")])})
    server = reading_server(fake_cms, engine, tmp_path, MemoryCache())
    ok(call(server, "read_file", contentId=5001, **COURSE))
    fake_cms.requests.clear()

    hits = ok(call(server, "search", query="dijkstra", course=2617))
    none = ok(call(server, "search", query="kruskal", course=2617))

    # The course page lists the PDF (read), a ZIP and a PPTX (not read), a
    # video and an item without a file.
    blocks = hits.split("\n\n")
    assert blocks[2].startswith("_Searched what has been read so far: ")
    assert blocks[3] == UNREAD
    assert blocks[4] == "### 1. Lecture 9 slides"
    assert none.split("\n\n")[3:] == [
        UNREAD,
        (
            "No results in this course among what has been read. That doesn't mean "
            "it isn't there: search again once the files above are read, or try "
            "other words, such as a synonym or the English term."
        ),
    ]
    assert [r.url for r in fake_cms.requests if "CourseViewStn" in r.url] == []


def test_the_notice_is_absent_when_every_file_is_read_or_the_page_is_not_cached(
    fake_cms: FakeCms, engine: Engine, tmp_path: Path
) -> None:
    serve(
        fake_cms,
        {
            PDF_URL: make_pdf([FakePage("Dijkstra's algorithm")]),
            ZIP_URL: make_zip([("lab5/notes.txt", b"Fake notes")]),
            PPTX_URL: make_pptx([FakeSlide("Fake tutorial", ["A bullet"])]),
        },
    )
    cached = reading_server(fake_cms, engine, tmp_path, MemoryCache())
    for content_id in (5001, 5002, 4990):
        ok(call(cached, "read_file", contentId=content_id, **COURSE))

    every_file_read = ok(call(cached, "search", query="dijkstra", course=2617))
    no_hits = ok(call(cached, "search", query="kruskal", course=2617))
    no_cache = reading_server(fake_cms, engine, tmp_path, None)
    page_not_cached = ok(call(no_cache, "search", query="dijkstra", course=2617))

    for output in (every_file_read, no_hits, page_not_cached):
        assert "not read yet" not in output
    assert no_hits.endswith(
        "No results in this course. Try other words, such as a synonym or the "
        "English term, or open the course or file it may be in first."
    )


def test_the_reply_says_which_hits_dont_have_all_the_words(
    fake_cms: FakeCms, engine: Engine
) -> None:
    user = add_user(engine)
    index = SearchIndex(engine)
    index.add(user, [item(1, "Lecture", "graphs"), item(2, "Lecture", "graph colors")])
    server = dev_server(
        fake_cms, search_index=SearchIndex(engine, local_user=UUID(user))
    )

    some = ok(call(server, "search", query="graph colors"))
    none = ok(call(server, "search", query="graph coloring"))
    every = ok(call(server, "search", query='"graph colors"'))

    others = "other forms of them or only some of them, best first._"
    assert (
        f"_Only the first hit has all of these words. The others have {others}" in some
    )
    assert f"_No text has all of these words. The hits have {others}" in none
    assert "all of these words" not in every
