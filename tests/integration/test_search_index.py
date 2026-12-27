"""The full-text index on Postgres (T043, D05): per-user `search_docs` filled by
course page and notification reads, and `file_pages.tsv` reached only through the
file access rule."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fake_cms import FakeCms
from file_reading import COURSE, PDF_URL, ZIP_URL, serve
from sqlalchemy import Engine, delete, func, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError
from tool_harness import call, dev_server

from giu_cms_mcp.dev import DEV_CACHE_USER_ID
from giu_cms_mcp.store.access import FileAccess, FileLink, readable_by
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.search import SearchDoc, SearchIndex, search_docs, search_query
from giu_cms_mcp.store.vault import users

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
SCOPE = "course:2617:70:"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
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


def item(content_id: int, title: str, body: str = "", scope: str = SCOPE) -> SearchDoc:
    return SearchDoc(
        key=f"{scope}item:{content_id}",
        kind="item",
        title=title,
        body=body,
        ref={"contentId": content_id},
    )


def hits(engine: Engine, user_id: UUID | str, query: str) -> list[str]:
    """The user's document keys matching `query`, best first."""
    match = search_docs.c.tsv.op("@@")(search_query(query))
    rank = func.ts_rank(search_docs.c.tsv, search_query(query))
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(search_docs.c.key)
                .where(search_docs.c.user_id == UUID(str(user_id)), match)
                .order_by(rank.desc(), search_docs.c.key)
            ).scalars()
        )


def keys(engine: Engine, user_id: str) -> set[str]:
    with engine.connect() as connection:
        return set(
            connection.execute(
                select(search_docs.c.key).where(search_docs.c.user_id == UUID(user_id))
            ).scalars()
        )


def test_migration_adds_the_index_tables(engine: Engine) -> None:
    schema = inspect(engine)
    assert {c["name"] for c in schema.get_columns("search_docs")} == {
        "user_id",
        "key",
        "kind",
        "ref",
        "title",
        "body",
        "tsv",
        "updated_at",
    }
    assert schema.get_pk_constraint("search_docs")["constrained_columns"] == [
        "user_id",
        "key",
    ]
    assert {i["name"] for i in schema.get_indexes("search_docs")} == {
        "search_docs_tsv_idx"
    }
    assert "file_pages_tsv_idx" in {i["name"] for i in schema.get_indexes("file_pages")}


def test_get_course_makes_the_course_page_searchable(
    fake_cms: FakeCms, engine: Engine
) -> None:
    serve(fake_cms, {})
    index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)

    call(dev_server(fake_cms, search_index=index), "get_course", **COURSE)

    user = str(DEV_CACHE_USER_ID)
    assert hits(engine, user, "milestone") == [f"{SCOPE}item:5002"]
    assert hits(engine, user, '"lab 5 moved"') == [
        f"{SCOPE}week:2026-11-30:announcement"
    ]
    # The title outranks the body.
    assert hits(engine, user, "project")[0] == f"{SCOPE}item:5002"


def test_rows_are_per_user_and_replacing_one_users_page_keeps_the_others(
    engine: Engine,
) -> None:
    a, b = add_user(engine), add_user(engine)
    index = SearchIndex(engine)
    page = [item(1, "Lab manual", "Recursion exercises"), item(2, "Quiz", "Arrays")]
    index.replace(a, SCOPE, page)
    index.replace(b, SCOPE, page)
    other_season = "course:2617:7:"
    index.replace(a, other_season, [item(3, "Old quiz", scope=other_season)])

    index.replace(a, SCOPE, [item(2, "Quiz", "Arrays")])

    assert keys(engine, a) == {f"{other_season}item:3", f"{SCOPE}item:2"}
    assert keys(engine, b) == {f"{SCOPE}item:1", f"{SCOPE}item:2"}
    assert hits(engine, a, "recursion") == []
    assert hits(engine, b, "recursion") == [f"{SCOPE}item:1"]


def test_replace_refuses_a_document_outside_its_scope(engine: Engine) -> None:
    a = add_user(engine)

    with pytest.raises(ValueError, match="scope"):
        SearchIndex(engine).replace(
            a, SCOPE, [item(1, "Elsewhere", scope="course:1:2:")]
        )


def test_add_keeps_a_detail_page_unless_told_to_overwrite(engine: Engine) -> None:
    a = add_user(engine)
    index = SearchIndex(engine)
    detail = SearchDoc(
        "notification:9", "notification", "Room change", "Hall B", {"notificationId": 9}
    )
    feed_row = SearchDoc(
        "notification:9", "notification", "Short", "", {"courseId": 2617}
    )

    index.add(a, [detail])
    index.add(a, [feed_row], overwrite=False)

    with engine.connect() as connection:
        row = connection.execute(
            select(search_docs.c.title, search_docs.c.body, search_docs.c.ref)
        ).one()
    assert tuple(row) == (
        "Room change",
        "Hall B",
        {"notificationId": 9, "courseId": 2617},
    )

    index.add(a, [feed_row])

    assert hits(engine, a, "hall") == []
    assert hits(engine, a, "short") == ["notification:9"]


def test_only_announcements_items_and_notifications_can_be_stored(
    engine: Engine,
) -> None:
    a = add_user(engine)

    with (
        pytest.raises(IntegrityError, match="search_docs_kind_check"),
        engine.begin() as connection,
    ):
        connection.execute(
            insert(search_docs).values(
                user_id=UUID(a),
                key="chat:1",
                kind="chat",
                ref={},
                title="",
                body="A group-chat message",
                updated_at=T0,
            )
        )


def test_a_users_documents_go_with_the_user(engine: Engine) -> None:
    a = add_user(engine)
    SearchIndex(engine).add(a, [item(1, "Lab manual")])

    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == UUID(a)))

    with engine.connect() as connection:
        assert (
            connection.execute(
                select(func.count()).select_from(search_docs)
            ).scalar_one()
            == 0
        )


def add_file_page(engine: Engine, url: str, page_text: str) -> None:
    with engine.begin() as connection:
        file_id = connection.execute(
            insert(files)
            .values(
                url=url,
                course_id=2617,
                season_id=70,
                week_id=1,
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(file_pages).values(
                file_id=file_id, inner_path="", page_no=1, text=page_text
            )
        )


def file_hits(engine: Engine, user_id: str, query: str) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(files.c.url)
                .join(file_pages, file_pages.c.file_id == files.c.id)
                .where(
                    file_pages.c.tsv.op("@@")(search_query(query)),
                    readable_by(UUID(user_id)),
                )
                .order_by(files.c.url)
            ).scalars()
        )


def test_file_text_is_found_only_for_a_user_with_access(engine: Engine) -> None:
    a, b = add_user(engine), add_user(engine)
    add_file_page(engine, PDF_URL, "Dijkstra's algorithm finds shortest paths.")
    add_file_page(engine, ZIP_URL, "Shortest paths again.")
    FileAccess(engine).record(a, [FileLink(PDF_URL, 5001, 2617, 70, "2026-11-30")])

    assert file_hits(engine, a, '"shortest paths"') == [PDF_URL]
    assert file_hits(engine, b, '"shortest paths"') == []


def test_a_very_long_page_is_indexed_up_to_the_limit(engine: Engine) -> None:
    # Over 1 MB of distinct words: more than one tsvector can hold uncapped.
    page_text = "start " + " ".join(f"w{i}" for i in range(200_000)) + " finish"
    a = add_user(engine)
    add_file_page(engine, PDF_URL, page_text)
    FileAccess(engine).record(a, [FileLink(PDF_URL, 5001, 2617, 70, "2026-11-30")])

    assert file_hits(engine, a, "start") == [PDF_URL]
    assert file_hits(engine, a, "finish") == []


def found(engine: Engine, user_id: str, query: str, **options: int) -> list[int | None]:
    """The content IDs `SearchIndex.search` returns, best first."""
    results = SearchIndex(engine).search(user_id, query, **options)
    return [hit.content_id for hit in results.hits]


def test_a_few_exact_hits_are_followed_by_other_forms_then_by_some_words(
    engine: Engine,
) -> None:
    a = add_user(engine)
    SearchIndex(engine).add(
        a,
        [
            item(1, "Coloring", "Only coloring, coloring and coloring"),
            item(2, "Unrelated", "Sorting arrays"),
            item(3, "Lecture", "The colored graphs of the exam"),
            item(4, "Lecture", "Graph and coloring"),
        ],
    )

    results = SearchIndex(engine).search(a, "graph coloring")

    assert [hit.content_id for hit in results.hits] == [4, 3, 1]
    assert (results.total, results.looser) == (3, 2)
    assert "<b>" not in results.hits[1].title
    assert found(engine, a, "the coloring of a graph")[0] == 4


@pytest.mark.parametrize(
    ("query", "body"),
    [
        ("queries", "One query"),
        ("query", "Many queries"),
        ("trees", "A tree"),
        ("set", "Two sets"),
        ("scheduling", "The scheduler schedules"),
    ],
)
def test_another_form_of_a_word_is_found(engine: Engine, query: str, body: str) -> None:
    a = add_user(engine)
    SearchIndex(engine).add(a, [item(1, "Lecture", body)])

    assert found(engine, a, query) == [1]


@pytest.mark.parametrize(
    "query",
    [
        '"graph coloring"',
        "graph coloring -exam",
        "kruskal or prim",
        "set",  # a short word isn't a prefix: "settings"
        "lab 5",  # nor is a number: "lab 50"
        "the of and",
    ],
)
def test_a_query_that_says_exactly_what_to_find_stays_exact(
    engine: Engine, query: str
) -> None:
    a = add_user(engine)
    SearchIndex(engine).add(a, [item(1, "Graphs", "Colored graphs, settings 50")])

    assert found(engine, a, query) == []


@pytest.mark.parametrize(
    "query", ["it's o'reilly", "back\\slash & (paren", "a:* | !b <-> c", "x' | 'y"]
)
def test_a_query_with_tsquery_syntax_is_only_words(engine: Engine, query: str) -> None:
    a = add_user(engine)
    SearchIndex(engine).add(a, [item(1, "Lecture", "Nothing about that")])

    assert found(engine, a, query) == []


def test_ten_exact_hits_need_no_looser_ones(engine: Engine) -> None:
    a = add_user(engine)
    index = SearchIndex(engine)
    index.add(a, [item(n, "Lecture", "graph coloring") for n in range(1, 11)])
    index.add(a, [item(11, "Lecture", "graphs")])

    results = index.search(a, "graph coloring")

    assert (results.total, results.looser) == (10, 0)


def test_the_pages_of_looser_hits_dont_overlap(engine: Engine) -> None:
    a = add_user(engine)
    index = SearchIndex(engine)
    index.add(a, [item(n, "Lecture", "graph coloring") for n in range(1, 4)])
    index.add(a, [item(n, "Lecture", "graphs") for n in range(4, 16)])

    first = found(engine, a, "graph coloring")
    second = found(engine, a, "graph coloring", offset=10)

    assert sorted(first[:3], key=str) == [1, 2, 3]
    assert len(first) == 10
    assert {*first, *second} == set(range(1, 16))
    past = index.search(a, "graph coloring", offset=20)
    assert (past.hits, past.total, past.looser) == ([], 15, 12)


def test_looser_hits_follow_the_access_rule(engine: Engine) -> None:
    a, b = add_user(engine), add_user(engine)
    add_file_page(engine, PDF_URL, "Shortest paths in graphs.")
    add_file_page(engine, ZIP_URL, "More graphs.")
    FileAccess(engine).record(a, [FileLink(PDF_URL, 5001, 2617, 70, "2026-11-30")])
    SearchIndex(engine).add(b, [item(9, "Another student's graphs")])

    assert found(engine, a, "graph coloring") == [5001]
    assert found(engine, b, "graph coloring") == [9]
    assert found(engine, a, "graph coloring", course_id=1) == []
