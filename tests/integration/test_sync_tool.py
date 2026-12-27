"""`sync` (T049) end to end: the fake CMS, Postgres, the file store and the worker's
jobs. A sync works in slices inside the student's requests, pauses (rate limit,
session) and goes on after their next tool call."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from file_reading import PDF_URL, PPTX_URL, ZIP_URL, FakeClock, reader
from file_reading import serve as serve_course_page
from generated_files import FakePage, make_pdf
from mcp.types import CallToolResult
from sqlalchemy import Engine, Text, cast, delete, insert, select, text
from tool_harness import (
    HTML,
    call,
    call_and_load,
    dev_server,
    fixture,
    page_requests,
)
from tool_harness import text as result_text

from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.cms.session_pool import (
    CmsCredentials,
    CredentialSource,
    ReconnectRequired,
)
from giu_cms_mcp.config import Secret
from giu_cms_mcp.dev import DEV_CACHE_USER_ID, DEV_USER_ID
from giu_cms_mcp.loading import RESERVED_REQUESTS
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH, course_page_path
from giu_cms_mcp.parsers.home import HOME_PATH
from giu_cms_mcp.store.access import FileAccess, readable_by
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.search import SearchIndex, search_query
from giu_cms_mcp.store.sync import (
    SyncCourse,
    SyncPosition,
    SyncScope,
    SyncState,
    SyncStateStore,
    sync_state,
)
from giu_cms_mcp.store.vault import users
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import sync as sync_tool
from giu_cms_mcp.worker.loop import job_handlers, run_one

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

CSEN = "| CSEN 401 \N{EN DASH} Example Programming Lab | 2617 | 70 |"
MATH = "| MATH 000 \N{EN DASH} Example Mathematics | 2618 | 70 |"
ONE_COURSE = {"course": 2617, "include_files": True}


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


@pytest.fixture
def one_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each `sync` call does exactly one step."""
    monkeypatch.setattr(sync_tool, "SYNC_SECONDS", 0.0)


def serve(fake_cms: FakeCms, files: dict[str, bytes]) -> None:
    """The course list, course 2617's page and `files`, plus the home page for
    `list_courses`, the other tool call that goes on with a paused sync."""
    serve_course_page(fake_cms, files)
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)


def serve_math_page(fake_cms: FakeCms) -> None:
    """Course 2618's page, at its own path, with its own file links."""
    body = fixture("normal", page="course_page").replace("2617", "2618")
    fake_cms.pages[course_page_path(2618, 70)] = Page(body=body, headers=HTML)


def course_page_requests(fake_cms: FakeCms) -> list[str]:
    return [url for url in page_requests(fake_cms) if COURSE_PAGE_PATH in url]


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


def drain_jobs(engine: Engine, store: FileStore) -> None:
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def file_hits(engine: Engine, phrase: str) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(files.c.url)
                .join(file_pages, file_pages.c.file_id == files.c.id)
                .where(
                    file_pages.c.tsv.op("@@")(search_query(phrase)),
                    readable_by(DEV_CACHE_USER_ID),
                )
                .distinct()
            ).scalars()
        )


def test_a_paused_sync_goes_on_after_the_next_call(
    fake_cms: FakeCms, engine: Engine, store: FileStore, one_step: None
) -> None:
    serve(fake_cms, {})
    serve_math_page(fake_cms)
    server = dev_server(
        fake_cms,
        file_access=FileAccess(engine, local_user=DEV_CACHE_USER_ID),
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        sync_state=SyncStateStore(engine, local_user=DEV_CACHE_USER_ID),
        load_courses=True,
    )

    first = ok(call(server, "sync"))
    assert first == (
        "## Sync: paused\n\n"
        "| Course | courseId | seasonId | Page |\n"
        "|---|---|---|---|\n"
        f"{CSEN} fetched |\n"
        f"{MATH} next |\n\n"
        "1 of 2 course pages fetched. 3 files found; call "
        "`sync(include_files=true)` to make their text searchable too.\n\n"
        "_Paused because this call's time for syncing is up. It goes on for a short "
        "while after this reply and after your next tool calls; call `sync()` again "
        "to see progress._"
    )
    assert len(course_page_requests(fake_cms)) == 1

    # Another tool call of the student goes on with the paused sync.
    ok(call_and_load(server, "list_courses"))
    assert len(course_page_requests(fake_cms)) == 2

    done = ok(call(server, "sync"))
    assert done == (
        "## Sync: done\n\n"
        "| Course | courseId | seasonId | Page |\n"
        "|---|---|---|---|\n"
        f"{CSEN} fetched |\n"
        f"{MATH} fetched |\n\n"
        "2 of 2 course pages fetched. 6 files found; call "
        "`sync(include_files=true)` to make their text searchable too.\n\n"
        "_Done: search now covers these course pages._"
    )
    # A finished sync only shows its progress: no page is fetched again.
    assert len(course_page_requests(fake_cms)) == 2


def test_after_a_sync_with_files_a_phrase_in_a_file_is_found(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pdf = make_pdf([FakePage("Fake lecture on Dijkstra shortest paths")])
    serve(fake_cms, {PDF_URL: pdf})
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID),
        sync_state=SyncStateStore(engine, local_user=DEV_CACHE_USER_ID),
    )

    first = ok(call(server, "sync", **ONE_COURSE))
    assert "## Sync: done" in first
    assert f"{CSEN} fetched | 3: 1 being read, 2 not downloaded |" in first
    assert "2 skipped (not on the CMS, too large or not downloadable)." in first
    assert "_Done fetching. 1 file is still being read" in first
    assert "`sync(course=2617, include_files=true)`" in first
    # Videos are never downloaded.
    assert not any(url.endswith(".mp4") for url in page_requests(fake_cms))

    drain_jobs(engine, store)
    assert file_hits(engine, '"shortest paths"') == [PDF_URL]
    found = ok(call(server, "search", query='"shortest paths"'))
    assert "the text of 1 file" in found
    assert "`contentId: 5001`" in found
    assert "Showing hit 1 of 1." in found

    again = ok(call(server, "sync", **ONE_COURSE))
    assert f"{CSEN} fetched | 3: 1 searchable, 2 not downloaded |" in again
    assert "1 of 3 files searchable." in again
    assert again.endswith("_Done: search now covers these courses and their files._")
    assert page_requests(fake_cms).count(f"https://cms.giu-uni.de{PDF_URL}") == 1


def test_sync_keeps_requests_for_the_student_under_the_rate_limit(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake page")])})
    limiter = RateLimiter(burst=RESERVED_REQUESTS + 1, clock=lambda: 1000.0)
    states = SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        sync_state=states,
        rate_limiter=limiter,
    )

    paused = ok(call(server, "sync", **ONE_COURSE))

    assert "## Sync: paused" in paused
    assert (
        "_Paused because this minute's CMS requests for it are used up. It goes on "
        "for a short while after this reply and after your next tool calls; call "
        "`sync(course=2617, include_files=true)` again to see progress._"
    ) in paused
    assert limiter.available(DEV_USER_ID) == RESERVED_REQUESTS
    # The student's own call still works, and the sync waits instead of using
    # the requests left.
    ok(call(server, "list_courses"))
    assert limiter.available(DEV_USER_ID) < RESERVED_REQUESTS
    saved = states.load(DEV_USER_ID)
    assert saved is not None
    assert saved.status == "paused"
    assert saved.position.reason == "rate_limited"


class ExpiringSource:
    """The dev credentials, until `expired` is set: then the student must reconnect."""

    expired = False

    def __init__(self, inner: CredentialSource) -> None:
        self._inner = inner

    async def credentials(self, user_id: str) -> CmsCredentials:
        if ExpiringSource.expired:
            raise ReconnectRequired()
        return await self._inner.credentials(user_id)

    async def mark_invalid(self, user_id: str) -> None:
        await self._inner.mark_invalid(user_id)


def test_a_sync_stops_when_the_session_ends_and_resumes_on_the_next_call(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake page")])})
    page = fake_cms.pages[COURSE_PAGE_PATH]
    pages_served = 0

    def course_page(_: requests.PreparedRequest) -> Page:
        # The session ends right after the first course page.
        nonlocal pages_served
        pages_served += 1
        if pages_served == 1:
            ExpiringSource.expired = True
        return page

    fake_cms.handlers[COURSE_PAGE_PATH] = course_page
    monkeypatch.setattr(ExpiringSource, "expired", False)
    states = SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        sync_state=states,
        source=ExpiringSource,
        load_courses=True,
    )

    paused = ok(call(server, "sync", **ONE_COURSE))

    assert "_Paused because the CMS session ended. " in paused
    saved = states.load(DEV_USER_ID)
    assert saved is not None
    assert saved.status == "paused"
    assert saved.position == SyncPosition(course=0, file=0, reason="session")
    assert files_downloaded(engine) == []

    # The student reconnects; their next tool call goes on with the sync.
    ExpiringSource.expired = False
    ok(call_and_load(server, "list_courses"))

    saved = states.load(DEV_USER_ID)
    assert saved is not None
    assert saved.status == "done"
    assert files_downloaded(engine) == [PDF_URL]
    assert "## Sync: done" in ok(call(server, "sync", **ONE_COURSE))


def files_downloaded(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(select(files.c.url)).scalars())


def test_sync_state_holds_no_credential(
    fake_cms: FakeCms, engine: Engine, store: FileStore, one_step: None
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake page")])})
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        sync_state=SyncStateStore(engine, local_user=DEV_CACHE_USER_ID),
    )

    ok(call(server, "sync", **ONE_COURSE))

    with engine.connect() as connection:
        row = connection.execute(
            select(cast(sync_state.c.scope, Text), cast(sync_state.c.position, Text))
        ).one()
    saved = f"{row[0]} {row[1]}"
    nt_hash = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
    for secret in (FAKE_USERNAME, FAKE_PASSWORD, nt_hash):
        assert secret.casefold() not in saved.casefold()
    assert "2617" in saved


def test_include_files_needs_the_file_reader(fake_cms: FakeCms, engine: Engine) -> None:
    serve(fake_cms, {})
    server = dev_server(
        fake_cms, sync_state=SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
    )

    result = call(server, "sync", include_files=True)

    assert result.is_error
    assert "**Error `unsupported`:** Reading files" in result_text(result)
    assert page_requests(fake_cms) == []


def test_a_season_without_courses_is_not_found(
    fake_cms: FakeCms, engine: Engine
) -> None:
    serve(fake_cms, {})
    server = dev_server(
        fake_cms, sync_state=SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
    )

    result = call(server, "sync", season=99)

    assert result.is_error
    assert "You have no courses in season 99." in result_text(result)


T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)


def add_user(engine: Engine) -> UUID:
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
    return user_id


def test_the_store_keeps_one_state_per_user_and_drops_it_with_the_user(
    engine: Engine,
) -> None:
    states = SyncStateStore(engine, clock=lambda: T0)
    a, b = add_user(engine), add_user(engine)
    course = SyncCourse(2617, 70, "CSEN 401", "Example Programming Lab", True)
    first = SyncState(SyncScope((course,), False), SyncPosition(), "paused")
    later = first.at(SyncPosition(course=1, skipped=1), "done")

    states.save(str(a), first)
    states.save(str(a), later)
    states.save(str(b), first)

    assert states.load(str(a)) == SyncState(
        later.scope, later.position, "done", updated_at=T0
    )
    assert states.load(str(b)) == SyncState(
        first.scope, first.position, "paused", updated_at=T0
    )
    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == a))
    assert states.load(str(a)) is None
    assert states.load(str(b)) is not None


def test_file_statuses_lists_the_users_files_of_the_scope(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake page")])})
    states = SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store, worker=False)),
        sync_state=states,
    )
    ok(call(server, "sync", **ONE_COURSE))

    course = SyncCourse(2617, 70, "CSEN 401", "Example Programming Lab", True)
    other = SyncCourse(2618, 70, "MATH 000", "Example Mathematics", True)

    statuses = states.file_statuses(DEV_USER_ID, [course])
    assert {(s.url, s.status) for s in statuses} >= {
        (PDF_URL, "queued"),
        (ZIP_URL, None),
        (PPTX_URL, None),
    }
    assert states.file_statuses(DEV_USER_ID, [other]) == []
