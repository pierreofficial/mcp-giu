"""Loading a course after a student opens it (T163): the fake CMS, Postgres, the file
store and the worker's jobs. Each test is one of the cases the owner was promised."""

import asyncio
import contextlib
import logging
import re
import threading
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import requests
from fake_cms import FakeCms, Page
from generated_files import FakePage, make_pdf
from mcp import Client
from mcp.types import CallToolResult
from reading_fixtures import COURSE, CourseItem, ReadingFixture, publish
from sqlalchemy import Engine, select, text, update
from tool_harness import (
    HTML,
    FakeCredentialSource,
    MemoryCache,
    call_and_load,
    dev_server,
    fixture,
    loading_done,
    page_requests,
)
from tool_harness import text as result_text

from giu_cms_mcp import loading
from giu_cms_mcp.cms import background
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import CmsPausedError
from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter, RateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.dev import DEV_CACHE_USER_ID
from giu_cms_mcp.loading import PAGE_REREAD_SECONDS, CourseLoader
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH
from giu_cms_mcp.parsers.home import HOME_PATH
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store import download
from giu_cms_mcp.store.access import file_access
from giu_cms_mcp.store.download import MAX_ATTEMPTS, RETRY_SECONDS, FileDownloader
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import (
    JOB_PRIORITY,
    LOADING_OCR_PRIORITY,
    LOADING_PRIORITY,
    JobKind,
    jobs,
    queue_job,
    raise_loading_job,
)
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import SearchIndex
from giu_cms_mcp.store.settings import COURSE_LOADING_PAUSED, write_flag
from giu_cms_mcp.store.sync import SyncCourse, SyncStateStore
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import sync as sync_tool
from giu_cms_mcp.tools.search import WAIT_SECONDS
from giu_cms_mcp.user_context import UserContext
from giu_cms_mcp.worker.loop import job_handlers, run_one

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

UPLOADS = "/Uploads/70/2617/9001/"
SEARCH = {"course": COURSE["course"]}
SYNC = {**COURSE, "include_files": True}


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine
    write_flag(migrated_engine, COURSE_LOADING_PAUSED, False)


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


class Clock:
    """The downloader's clock, which the test moves."""

    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def second_cms(fake_cms: FakeCms) -> FakeCms:
    """The same student's account on another connection."""
    return FakeCms(fake_cms._nt_hash)


def lecture(
    number: int, body: str = "", *, version: int = 0, data: bytes | None = None
) -> CourseItem:
    """Lecture `number`. Another `version` is a new upload, so it has another URL."""
    data = data or make_pdf([FakePage(body or f"Fake lecture {number}")])
    item = ReadingFixture("lecture.pdf", "", f"Lecture {number}", "pdf", data, ())
    return CourseItem(item, 7000 + number, f"{UPLOADS}{version}_{number:03}.pdf")


def downloads(fake_cms: FakeCms) -> list[str]:
    """The course files requested from the CMS, in order."""
    urls = [
        url.removeprefix("https://cms.giu-uni.de") for url in page_requests(fake_cms)
    ]
    return [url for url in urls if url.startswith("/Uploads/")]


def page_reads(fake_cms: FakeCms) -> int:
    return sum(COURSE_PAGE_PATH in url for url in page_requests(fake_cms))


def urls(items: Sequence[CourseItem]) -> list[str]:
    return [item.url for item in items]


def stored(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.scalars(select(files.c.url)))


def ok(result: CallToolResult) -> str:
    assert not result.is_error, result_text(result)
    return result_text(result)


class World:
    """One student's server on the fake CMS. `restart` replaces it, as a deploy does."""

    def __init__(self, fake_cms: FakeCms, engine: Engine, store: FileStore) -> None:
        self.cms, self.engine, self.store = fake_cms, engine, store
        self.cache = MemoryCache()
        self.clock = Clock()
        self.restart()

    def restart(self, **options: Any) -> GiuServer:
        self.downloader = FileDownloader(self.engine, self.store, clock=self.clock)
        self.server = dev_server(
            self.cms,
            file_reader=FileReader(self.downloader, self.engine),
            cache=self.cache,
            search_index=SearchIndex(self.engine, local_user=DEV_CACHE_USER_ID),
            load_courses=True,
            global_limiter=GlobalRateLimiter(per_second=1000),
            **options,
        )
        return self.server

    def call(self, tool: str, **arguments: Any) -> str:
        """The tool's reply, after the loading it started ended."""
        return ok(call_and_load(self.server, tool, **arguments))

    def open(self) -> str:
        return self.call("get_course", **COURSE)

    def run_calls(self, *steps: Callable[[], object] | str) -> None:
        """Tool names called on one running server, waiting for the loading after each;
        a function between them changes something."""

        async def scenario(client: Client) -> None:
            for step in steps:
                if isinstance(step, str):
                    arguments = COURSE if step == "get_course" else {}
                    ok(await client.call_tool(step, arguments))
                    await loading_done()
                else:
                    step()

        self.run(scenario)

    def run(self, scenario: Callable[[Client], Awaitable[None]]) -> None:
        """Several calls in one connection, with the server running all the time."""

        async def main() -> None:
            async with Client(self.server) as client:
                await scenario(client)

        asyncio.run(main())

    def read_all(self) -> None:
        """The worker reads every stored file."""
        handlers = job_handlers(self.engine, self.store)
        while run_one(self.engine, "worker-a", handlers):
            pass

    @contextlib.contextmanager
    def worker(self) -> Iterator[None]:
        """A worker reading files while the block runs."""
        stopped = threading.Event()
        handlers = job_handlers(self.engine, self.store)

        def work() -> None:
            while not stopped.is_set():
                if not run_one(self.engine, "worker-a", handlers):
                    stopped.wait(0.02)

        thread = threading.Thread(target=work)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join()


@pytest.fixture
def world(fake_cms: FakeCms, engine: Engine, store: FileStore) -> World:
    return World(fake_cms, engine, store)


def hold(fake_cms: FakeCms, item: CourseItem) -> threading.Event:
    """The CMS sends `item`'s file only once the returned event is set."""
    gate = threading.Event()
    fake_cms.pages[item.url] = Page(
        body=item.fixture.data, headers={"Content-Type": "application/pdf"}, gate=gate
    )
    return gate


async def until(condition: Callable[[], object], seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        await asyncio.sleep(0.01)


# The reply comes first ----------------------------------------------------------


def test_the_reply_comes_before_any_file_and_the_rest_follows(world: World) -> None:
    items = [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        reply = ok(await client.call_tool("get_course", COURSE))
        assert "Lecture 1" in reply
        assert stored(world.engine) == set()
        gate.set()
        await loading_done()

    world.run(scenario)

    assert downloads(world.cms) == urls(items)
    assert stored(world.engine) == set(urls(items))


def test_loading_asks_for_no_credentials(world: World) -> None:
    """Requirement 2: it uses the open session, so the vault isn't opened for it."""
    lookups: list[str] = []

    class Counted:
        def __init__(self, inner: CredentialSource) -> None:
            self.inner = inner

        async def credentials(self, user_id: str) -> CmsCredentials:
            lookups.append(user_id)
            return await self.inner.credentials(user_id)

        async def mark_invalid(self, user_id: str) -> None:
            await self.inner.mark_invalid(user_id)

    items = [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    world.restart(source=Counted)

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        during_the_call = len(lookups)
        await loading_done()
        assert len(lookups) == during_the_call

    world.run(scenario)

    assert len(downloads(world.cms)) == 4
    assert world.cms.logins == 1


def test_a_cached_reply_after_a_restart_doesnt_wait_for_the_login(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = [lecture(1), lecture(2)]
    publish(world.cms, items)
    write_flag(world.engine, COURSE_LOADING_PAUSED, True)
    world.open()
    write_flag(world.engine, COURSE_LOADING_PAUSED, False)
    world.restart()
    world.cms.authenticated = False
    logins = world.cms.logins
    logging_in, let_in = threading.Event(), threading.Event()
    verify = world.cms._verify

    def slow_login(token: bytes) -> bool:
        logging_in.set()
        let_in.wait(10)
        return verify(token)

    monkeypatch.setattr(world.cms, "_verify", slow_login)

    async def scenario(client: Client) -> None:
        assert "Lecture 2" in ok(await client.call_tool("get_course", COURSE))
        assert world.cms.logins == logins
        await until(logging_in.is_set)
        # Nor does the next one, while the login runs.
        assert "Lecture 2" in ok(await client.call_tool("get_course", COURSE))
        assert world.cms.logins == logins
        let_in.set()
        await loading_done()

    world.run(scenario)

    assert world.cms.logins == logins + 1
    assert downloads(world.cms) == urls(items)


def test_the_off_switch_stops_a_running_loading(world: World) -> None:
    items = [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: downloads(world.cms))
        write_flag(world.engine, COURSE_LOADING_PAUSED, True)
        gate.set()
        await loading_done()

    world.run(scenario)
    assert downloads(world.cms) == urls(items[:1])

    world.open()
    assert downloads(world.cms) == urls(items[:1])
    found = world.call("search", query="lecture", **SEARCH)
    assert "`sync(course=2617, season=70, include_files=true)`" in found
    assert "is reading" not in found

    write_flag(world.engine, COURSE_LOADING_PAUSED, False)
    world.open()
    assert downloads(world.cms) == urls(items)


@pytest.fixture
def paused_sync(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """Each `sync` call does one step, and the loader goes on with it."""
    monkeypatch.setattr(sync_tool, "SYNC_SECONDS", 0.0)
    monkeypatch.setattr(background, "GIVE_WAY_SECONDS", 0.2)
    world.restart(sync_state=SyncStateStore(world.engine, local_user=DEV_CACHE_USER_ID))
    return world


def test_the_off_switch_stops_a_paused_sync(paused_sync: World) -> None:
    world, items = paused_sync, [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("sync", SYNC))
        await until(lambda: downloads(world.cms))
        write_flag(world.engine, COURSE_LOADING_PAUSED, True)
        gate.set()
        await loading_done()

    world.run(scenario)
    assert downloads(world.cms) == urls(items[:1])


def test_a_repeated_sync_doesnt_wait_for_the_loader(paused_sync: World) -> None:
    world, items = paused_sync, [lecture(n) for n in range(1, 3)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("sync", SYNC))
        await until(lambda: downloads(world.cms))
        # The loader's download hangs: the call takes over instead of waiting for it.
        again = asyncio.create_task(client.call_tool("sync", SYNC))
        await until(lambda: len(downloads(world.cms)) == 2, seconds=3)
        gate.set()
        ok(await again)
        await loading_done()

    world.run(scenario)
    assert stored(world.engine) == set(urls(items))


# 1. New file on the course page ---------------------------------------------------


def test_a_new_file_is_loaded_after_a_reply_from_the_cache(world: World) -> None:
    items = [lecture(1), lecture(2)]
    publish(world.cms, items)
    world.open()
    assert page_reads(world.cms) == 1

    # Too soon to read the page again: nothing is asked of the CMS.
    publish(world.cms, [*items, lecture(3)])
    world.cache.advance(timedelta(seconds=PAGE_REREAD_SECONDS - 1))
    before = len(page_requests(world.cms))
    world.open()
    assert len(page_requests(world.cms)) == before

    world.cache.advance(timedelta(seconds=2))
    reply = world.open()
    assert "Lecture 3" not in reply
    assert page_reads(world.cms) == 2
    assert downloads(world.cms) == urls([*items, lecture(3)])
    assert "Lecture 3" in world.open()


def test_a_search_without_results_reads_the_page_again_first(world: World) -> None:
    publish(world.cms, [lecture(1)])
    world.open()
    world.read_all()
    publish(world.cms, [lecture(1), lecture(2, "Fake text on Dijkstra")])
    world.cache.advance(timedelta(seconds=PAGE_REREAD_SECONDS + 1))

    with world.worker():
        found = world.call("search", query="dijkstra", **SEARCH)

    assert "`contentId: 7002`" in found
    assert "Showing hit 1 of 1." in found


def test_a_search_says_so_when_the_page_cant_be_read_again(world: World) -> None:
    publish(world.cms, [lecture(1)])
    world.open()
    world.read_all()
    world.cms.pages[COURSE_PAGE_PATH] = Page(status=503)
    world.cache.advance(timedelta(seconds=PAGE_REREAD_SECONDS + 1))

    found = world.call("search", query="dijkstra", **SEARCH)

    assert "The course page couldn't be read just now" in found
    assert "That doesn't mean it isn't there" in found


# 2 and 3. Replaced and removed files -------------------------------------------------


def test_search_uses_only_the_current_version_of_a_file(world: World) -> None:
    publish(world.cms, [lecture(1, "Fake quicksort, first upload")])
    world.open()
    world.read_all()
    assert "first upload" in world.call("search", query="quicksort", **SEARCH)

    new = lecture(1, "Fake quicksort, second upload", version=1)
    publish(world.cms, [new])
    world.cache.advance(timedelta(minutes=31))
    world.open()
    world.read_all()

    for arguments in ({}, SEARCH):
        found = world.call("search", query="quicksort", **arguments)
        assert "second upload" in found
        assert "first upload" not in found


def test_a_removed_file_leaves_search_and_stays_readable_with_a_note(
    world: World,
) -> None:
    kept, removed = lecture(1), lecture(2, "Fake text on Dijkstra")
    publish(world.cms, [kept, removed])
    world.open()
    world.read_all()
    assert "Showing hit 1 of 1." in world.call("search", query="dijkstra", **SEARCH)

    publish(world.cms, [kept])
    world.cache.advance(timedelta(minutes=31))
    world.open()

    assert "No results" in world.call("search", query="dijkstra", **SEARCH)
    for name in ({"contentId": 7002}, {"url": removed.url}):
        read = world.call("read_file", **COURSE, **name)
        assert "Dijkstra" in read
        assert "**This file is no longer on the course page.**" in read
    assert "no longer on" not in world.call("read_file", contentId=7001, **COURSE)
    # A file of another course was never on this page.
    with world.engine.begin() as connection:
        connection.execute(
            update(file_access)
            .where(file_access.c.file_url == removed.url)
            .values(course_id=1)
        )
    with pytest.raises(AssertionError, match="give that course and season"):
        world.call("read_file", **COURSE, url=removed.url)

    # It comes back.
    publish(world.cms, [kept, removed])
    world.cache.advance(timedelta(minutes=31))
    world.open()
    assert "Showing hit 1 of 1." in world.call("search", query="dijkstra", **SEARCH)
    assert len(downloads(world.cms)) == 2


@pytest.mark.parametrize(
    "faulty",
    [
        pytest.param(None, id="no items"),
        pytest.param(Page(status=503), id="fetch fails"),
        pytest.param(Page(body="<html>changed</html>", headers=HTML), id="layout"),
    ],
)
def test_a_faulty_page_never_means_every_file_was_removed(
    world: World, faulty: Page | None
) -> None:
    publish(world.cms, [lecture(1, "Fake text on Dijkstra")])
    world.open()
    world.read_all()
    world.cache.advance(timedelta(minutes=31))
    if faulty is None:
        world.cms.pages[COURSE_PAGE_PATH] = Page(
            body=fixture("empty", page="course_page"), headers=HTML
        )
    else:
        world.cms.pages[COURSE_PAGE_PATH] = faulty

    call_and_load(world.server, "get_course", **COURSE)

    assert "Showing hit 1 of 1." in world.call("search", query="dijkstra", **SEARCH)


# 4. File added while the course is loading, and restarts --------------------------------


def test_files_added_and_a_restart_while_loading_skip_and_repeat_nothing(
    world: World,
) -> None:
    items = [lecture(n) for n in range(2, 6)]
    publish(world.cms, items)
    gate = hold(world.cms, items[1])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: len(downloads(world.cms)) == 2)
        # The server stops here, with the second file half downloaded.

    world.run(scenario)
    assert stored(world.engine) == {items[0].url}
    gate.set()

    # The new files are before and between the others on the page.
    now = [lecture(1), items[0], lecture(9), *items[1:]]
    publish(world.cms, now)
    world.cache.advance(timedelta(seconds=PAGE_REREAD_SECONDS + 1))
    world.cms.requests.clear()
    world.restart()
    world.open()

    assert downloads(world.cms) == urls([i for i in now if i is not items[0]])
    assert stored(world.engine) == set(urls(now))


# 5. Failures ---------------------------------------------------------------------------


def test_a_missing_file_is_tried_once_and_named_with_its_reason(world: World) -> None:
    items = [lecture(1), lecture(2)]
    publish(world.cms, items)
    world.cms.pages[items[0].url] = Page(status=404)

    world.open()
    world.clock.now += 100 * RETRY_SECONDS
    world.open()
    assert downloads(world.cms) == urls(items)

    world.read_all()
    found = world.call("search", query="dijkstra", **SEARCH)
    assert "Can't be read, so not searched: " in found
    assert "Lecture 1" in found
    assert "The CMS doesn't have this file." in found
    # It isn't "being read" forever.
    assert "Incomplete results" not in found


def test_a_failing_download_is_tried_again_later_a_limited_number_of_times(
    world: World,
) -> None:
    items = [lecture(1), lecture(2)]
    publish(world.cms, items)
    world.cms.pages[items[0].url] = Page(status=500)

    world.open()
    world.open()
    assert downloads(world.cms).count(items[0].url) == 1
    world.read_all()
    assert "Incomplete results" in world.call("search", query="dijkstra", **SEARCH)

    for _ in range(MAX_ATTEMPTS + 2):
        world.clock.now += RETRY_SECONDS
        world.open()

    assert downloads(world.cms).count(items[0].url) == MAX_ATTEMPTS
    assert downloads(world.cms).count(items[1].url) == 1


@pytest.mark.parametrize("failed", ["extract", "ocr"])
def test_only_a_temporary_extraction_failure_is_tried_again(
    world: World, failed: JobKind
) -> None:
    corrupt = lecture(1, data=b"%PDF-1.7 not a PDF")
    unlucky = lecture(2, "Fake text on Dijkstra")
    publish(world.cms, [corrupt, unlucky])
    world.open()
    world.read_all()
    with world.engine.begin() as connection:
        connection.execute(
            update(files)
            .where(files.c.url == unlucky.url)
            .values(status="failed", error="Unexpected error (OSError)")
        )
        if failed == "ocr":
            file_id = connection.scalar(
                select(files.c.id).where(files.c.url == unlucky.url)
            )
            assert file_id is not None
            queue_job(connection, kind="ocr", file_id=file_id, payload={})
        connection.execute(
            update(jobs)
            .where(jobs.c.kind == failed)
            .values(
                status="failed",
                locked_at=text(f"now() - interval '{RETRY_SECONDS + 1} seconds'"),
            )
        )

    def extractions() -> dict[str, int]:
        query = select(files.c.url, jobs.c.id).join(jobs, jobs.c.file_id == files.c.id)
        counts = dict.fromkeys(urls([corrupt, unlucky]), 0)
        with world.engine.connect() as connection:
            for url, _ in connection.execute(query.where(jobs.c.kind == "extract")):
                counts[url] += 1
        return counts

    world.open()
    world.read_all()

    assert extractions() == {corrupt.url: 1, unlucky.url: 2}
    assert "Showing hit 1 of 1." in world.call("search", query="dijkstra", **SEARCH)


# 6. The student goes first ------------------------------------------------------------------


def test_a_file_a_student_waits_for_is_read_before_the_loaded_ones(
    world: World,
) -> None:
    items = [lecture(n) for n in range(1, 4)]
    publish(world.cms, items)
    world.open()

    def priorities() -> dict[str, int]:
        query = select(files.c.url, jobs.c.priority).join(
            jobs, jobs.c.file_id == files.c.id
        )
        with world.engine.connect() as connection:
            return {u: p for u, p in connection.execute(query)}

    assert priorities() == dict.fromkeys(urls(items), LOADING_PRIORITY)

    # The worker isn't running, so the call gives up waiting.
    world.server = world.restart()
    asyncio.run(_abandon(world, "read_file", contentId=7003, **COURSE))

    assert priorities()[items[2].url] == JOB_PRIORITY["extract"]
    assert priorities()[items[0].url] == LOADING_PRIORITY


def test_ocr_queued_after_the_student_asked_goes_first_too(world: World) -> None:
    publish(world.cms, [lecture(1)])
    world.open()
    with world.engine.begin() as connection:
        file_id = connection.execute(select(files.c.id)).scalar_one()
        raise_loading_job(connection, file_id)
        # The extraction ran meanwhile, with the priority it was queued with.
        ocr = queue_job(
            connection,
            kind="ocr",
            file_id=file_id,
            payload={},
            priority=LOADING_OCR_PRIORITY,
        )
        raise_loading_job(connection, file_id)
        priority = connection.scalar(select(jobs.c.priority).where(jobs.c.id == ocr))
    assert priority == JOB_PRIORITY["ocr"]


async def _abandon(world: World, tool: str, **arguments: Any) -> None:
    """Call `tool` and stop waiting for its reply after a second."""
    async with Client(world.server) as client:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(client.call_tool(tool, arguments), 1.0)


def test_the_students_request_goes_before_the_next_download(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(background, "GIVE_WAY_SECONDS", 0.2)
    items = [lecture(n) for n in range(1, 6)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: downloads(world.cms))
        # The first download hangs: it gives way, and the student isn't kept waiting.
        started = time.monotonic()
        ok(await client.call_tool("list_courses", {"refresh": True}))
        assert time.monotonic() - started < 2
        gate.set()
        await loading_done()

    world.run(scenario)

    asked = [url.rsplit("/", 1)[-1] for url in page_requests(world.cms)]
    first = items[0].url.rsplit("/", 1)[-1]
    after = asked[asked.index(first) + 1 :]
    assert after[0] == HOME_PATH.rsplit("/", 1)[-1]
    # Nothing is lost: the stopped file is downloaded again.
    assert stored(world.engine) == set(urls(items))


def test_the_files_closest_to_the_question_are_read_first(world: World) -> None:
    items = [lecture(n) for n in range(1, 9)]
    items[5] = lecture(6, "Fake text on Dijkstra")
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    with world.worker():

        async def scenario(client: Client) -> None:
            arguments = {"query": "dijkstra lecture 6", **SEARCH}
            found = ok(await client.call_tool("search", arguments))
            # Answered from the closest file while the others are still unread.
            assert "`contentId: 7006`" in found
            assert "**Incomplete results:** 7 files in this course are not" in found
            assert "Lecture 1 (`contentId: 7001`)" in found
            gate.set()

        world.run(scenario)

    assert downloads(world.cms)[0] == items[5].url


def test_a_search_doesnt_wait_while_a_crowd_loads(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = [lecture(1, "Fake text on Dijkstra"), lecture(2)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])
    monkeypatch.setattr(loading, "CROWD", 0)

    async def scenario(client: Client) -> None:
        started = time.monotonic()
        arguments = {"query": "dijkstra lecture 1", **SEARCH}
        found = ok(await client.call_tool("search", arguments))
        assert time.monotonic() - started < WAIT_SECONDS / 2
        assert "Lecture 1 (`contentId: 7001`)" in found
        gate.set()
        await loading_done()

    world.run(scenario)
    # The question still decides what is loaded first.
    assert downloads(world.cms)[0] == items[0].url


def test_a_search_names_files_with_ocr_left_and_doesnt_wait_for_them(
    world: World,
) -> None:
    pages = [FakePage("Fake text on Dijkstra"), FakePage("Fake scan", scanned=True)]
    publish(world.cms, [lecture(1, data=make_pdf(pages))])
    world.open()
    assert run_one(world.engine, "worker-a", job_handlers(world.engine, world.store))

    started = time.monotonic()
    missed = world.call("search", query="voronoi", **SEARCH)
    found = world.call("search", query="dijkstra", **SEARCH)

    assert time.monotonic() - started < WAIT_SECONDS
    assert "That doesn't mean it isn't there" in missed
    notice = "the text in pictures and scans of 1 file is still being read: Lecture 1"
    assert notice in re.sub(r"\d+\\*\. ", "", found)
    assert "`contentId: 7001`" in found


# 7. The session, the CMS, the limits and the server ----------------------------------------


def test_loading_stops_when_the_session_ends_and_goes_on_with_the_next_call(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    items = [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    gate = hold(world.cms, items[1])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: len(downloads(world.cms)) == 2)
        world.cms.authenticated = False
        gate.set()
        await loading_done()
        # Loading never logs in to keep going.
        assert world.cms.logins == 1
        assert len(stored(world.engine)) == 2
        ok(await client.call_tool("list_courses", {"refresh": True}))
        await loading_done()

    with caplog.at_level(logging.INFO, "giu_cms_mcp.loading"):
        world.run(scenario)

    assert stored(world.engine) == set(urls(items))
    assert world.cms.logins == 2
    assert reasons(caplog) == ["session", "done"]


def reasons(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Why each loading ended, from the logs."""
    return [
        getattr(record, "reason", "")
        for record in caplog.records
        if record.message == "course_loading"
    ]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (requests.ConnectionError("down"), "cms_unavailable"),
        (CmsPausedError(), "cms_paused"),
    ],
)
def test_a_cms_that_cant_be_reached_ends_loading_without_an_error(
    world: World,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    reason: str,
) -> None:
    items = [lecture(n) for n in range(1, 4)]
    publish(world.cms, items)

    def fail(request: requests.PreparedRequest) -> Page:
        raise error

    world.cms.handlers[items[1].url] = fail

    def recover() -> None:
        assert stored(world.engine) == {items[0].url}
        assert reasons(caplog) == [reason]
        del world.cms.handlers[items[1].url]
        world.clock.now += RETRY_SECONDS

    with caplog.at_level(logging.INFO, "giu_cms_mcp.loading"):
        world.run_calls("get_course", recover, "list_courses")

    assert stored(world.engine) == set(urls(items))


def test_loading_has_its_own_allowance_and_goes_on_when_it_refills(
    world: World,
) -> None:
    now = [1000.0]
    items = [lecture(n) for n in range(1, 6)]
    publish(world.cms, items)
    world.restart(
        loading_limiter=RateLimiter(per_minute=60, burst=2, clock=lambda: now[0]),
        rate_limiter=RateLimiter(burst=4, clock=lambda: now[0]),
    )

    def refill() -> None:
        # Files don't use the four requests the student has for pages.
        assert downloads(world.cms) == urls(items[:2])
        now[0] += 2

    world.run_calls("get_course", "list_courses", refill, "list_courses")

    assert downloads(world.cms) == urls(items[:4])


def test_a_stopping_server_doesnt_wait_for_a_download(world: World) -> None:
    items = [lecture(1), lecture(2)]
    publish(world.cms, items)
    hold(world.cms, items[0])
    stopping = [0.0]

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: downloads(world.cms))
        stopping[0] = time.monotonic()

    world.run(scenario)

    assert time.monotonic() - stopping[0] < 3
    assert stored(world.engine) == set()

    # The download's own thread ends too, and deletes its temporary file.
    originals = world.store.root / download.ORIGINALS

    def deleted() -> bool:
        return not originals.exists() or not list(originals.iterdir())

    asyncio.run(until(deleted, seconds=2))


# 8. The student leaves, or opens many courses ------------------------------------------------


def test_loading_ends_after_its_time_and_the_next_call_goes_on(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    items = [lecture(n) for n in range(1, 5)]
    publish(world.cms, items)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: downloads(world.cms))
        monkeypatch.setattr(loading, "LOADING_SECONDS", 0.0)
        gate.set()
        await loading_done()
        assert downloads(world.cms) == urls(items[:1])
        monkeypatch.undo()
        ok(await client.call_tool("list_courses", {}))
        await loading_done()

    with caplog.at_level(logging.INFO, "giu_cms_mcp.loading"):
        world.run(scenario)

    assert reasons(caplog) == ["time", "done"]
    assert downloads(world.cms) == urls(items)


def test_the_course_opened_last_is_loaded_first(world: World) -> None:
    other = [lecture(n, version=5) for n in (1, 2)]
    publish(world.cms, other)
    body = str(world.cms.pages[COURSE_PAGE_PATH].body)
    items = [lecture(n) for n in range(1, 4)]
    publish(world.cms, items)
    path = f"{COURSE_PAGE_PATH}?id=2618&sid=70"
    world.cms.pages[path] = Page(body=body.replace("2617", "2618"), headers=HTML)
    others = [url.replace("2617", "2618") for url in urls(other)]
    for item, url in zip(other, others, strict=True):
        world.cms.pages[url] = Page(body=item.fixture.data)
    gate = hold(world.cms, items[0])

    async def scenario(client: Client) -> None:
        ok(await client.call_tool("get_course", COURSE))
        await until(lambda: downloads(world.cms))
        second = asyncio.create_task(
            client.call_tool("get_course", {"course": 2618, "season": 70})
        )
        gate.set()
        ok(await second)
        await loading_done()

    world.run(scenario)

    # One course at a time: all of the second one, then the rest of the first.
    asked = downloads(world.cms)
    first_other = asked.index(others[0])
    assert asked[first_other : first_other + 2] == others
    assert set(asked) == {*urls(items), *others}
    assert asked[-1] == items[-1].url


def test_listing_the_courses_loads_nothing(world: World) -> None:
    publish(world.cms, [lecture(1)])

    world.call("list_courses")
    world.call("list_courses", season="all")

    assert downloads(world.cms) == []
    assert page_reads(world.cms) == 0


# 9. Large files --------------------------------------------------------------------------------


def test_a_large_file_waits_for_the_small_ones_and_a_video_is_never_downloaded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(download, "LARGE_FILE_BYTES", 50_000)
    items = [lecture(1, data=b"%PDF-1.7" + b"x" * 60_000), lecture(2), lecture(3)]
    publish(world.cms, items)
    world.cms.pages[items[0].url] = Page(
        body=items[0].fixture.data, headers={"Content-Length": "60008"}
    )

    world.open()

    # It is asked for once to learn its size, then after the small ones.
    assert downloads(world.cms) == urls([items[0], items[1], items[2], items[0]])
    assert stored(world.engine) == set(urls(items))


# 10. Two students ------------------------------------------------------------------------------


class Classmates:
    """Students who open the same course on one server, each with their own CMS
    connection."""

    def __init__(self, engine: Engine, store: FileStore, cms: Sequence[FakeCms]):
        transports = iter(cms)

        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=next(transports)
            )

        pool = SessionPool(
            FakeCredentialSource(),
            client_factory=client,
            global_limiter=GlobalRateLimiter(per_second=1000),
        )
        cache = MemoryCache()
        self.loader = CourseLoader(
            pool,
            FileReader(FileDownloader(engine, store), engine),
            lambda user_id, session: UserContext(
                user_id, pool, cache=cache, background=session
            ),
        )

    async def open(self, user_id: str) -> None:
        course = SyncCourse(2617, 70, "CSEN 401", "Example Programming Lab", True)
        self.loader.opened(user_id, course)
        await self.loader.wake(user_id)


def test_classmates_share_the_work_and_nobody_gets_stuck(
    engine: Engine, store: FileStore, fake_cms: FakeCms, second_cms: FakeCms
) -> None:
    items = [lecture(n) for n in range(1, 9)]
    publish(fake_cms, items)
    publish(second_cms, items)
    # The first student's connection hangs on the first file.
    gate = hold(fake_cms, items[0])

    async def main() -> None:
        classmates = Classmates(engine, store, [fake_cms, second_cms])
        await classmates.open("student-1")
        await until(lambda: downloads(fake_cms))
        await classmates.open("student-2")
        # The second one loads the others meanwhile, and waits for that one.
        await until(lambda: len(stored(engine)) == 7)
        assert classmates.loader.running("student-2")
        # The first student's session ends in the middle of it.
        fake_cms.pages[items[0].url] = Page(status=500)
        student = classmates.loader._students["student-1"]
        assert student.task is not None
        student.task.cancel()
        await loading_done()
        await classmates.loader.close()

    asyncio.run(main())

    assert stored(engine) == set(urls(items))
    assert downloads(fake_cms) == [items[0].url]
    assert sorted(downloads(second_cms)) == sorted(urls(items))
    gate.set()


# Grade weights (T170) -------------------------------------------------------------


def test_grade_weights_in_a_new_course_are_not_known_until_its_files_are_read(
    world: World,
) -> None:
    grading = lecture(5, "Quizzes 20%\nMidterm 30%\nFinal exam 50%")
    items = [*(lecture(n) for n in range(1, 5)), grading]
    publish(world.cms, items)
    again = '`outline(course=2617, season=70, task="grades")`'

    first = world.call("outline", task="grades", **COURSE)
    world.read_all()
    then = world.call("outline", task="grades", **COURSE)

    assert "**Not known yet.**" in first
    assert "**Not read yet:** 5 files" in first
    assert "`contentId: 7005`" in first
    assert f"The server is reading them now: call {again} again in a minute." in first
    assert "No grade weights found" not in first
    assert "Quizzes 20%\nMidterm 30%\nFinal exam 50%" in then
    assert "Not read yet" not in then


def test_with_loading_off_the_grades_task_says_how_to_get_the_files(
    world: World,
) -> None:
    publish(world.cms, [lecture(1)])
    write_flag(world.engine, COURSE_LOADING_PAUSED, True)

    output = world.call("outline", task="grades", **COURSE)

    assert "**Not known yet.**" in output
    assert "Run `sync(course=2617, season=70, include_files=true)`, then" in output
    assert "is reading" not in output
