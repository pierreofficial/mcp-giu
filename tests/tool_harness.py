"""Shared helpers for tests that call tools on a dev server backed by `FakeCms`."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from mcp.client import Client
from mcp.types import CallToolResult, TextContent
from sqlalchemy import ColumnElement

from giu_cms_mcp.announcement_diff import diff_announcements
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import GlobalLimiter, RateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import DEV_CACHE_USER_ID, create_dev_server
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.access import FileAccess, FileLink
from giu_cms_mcp.store.announcements import AnnouncementChange, SinceLastLooked
from giu_cms_mcp.store.cache import CacheEntry, Json
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import (
    HITS_PER_PAGE,
    SearchCoverage,
    SearchDoc,
    SearchHit,
    SearchResults,
)
from giu_cms_mcp.store.sync import SyncStore
from giu_cms_mcp.user_context import (
    AccessStore,
    AnnouncementHistoryStore,
    ArchiveSearchStore,
    CacheStore,
    SearchStore,
    UserContext,
)

FIXTURES = Path(__file__).parent / "fixtures" / "cms"
HTML = {"Content-Type": "text/html; charset=utf-8"}
CMS = "https://cms.giu-uni.de"


def fixture(name: str, page: str = "home") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def dev_server(
    fake_cms: FakeCms,
    password: str = FAKE_PASSWORD,
    file_reader: FileReader | None = None,
    cache: CacheStore | None = None,
    file_access: AccessStore | None = None,
    history: AnnouncementHistoryStore | None = None,
    search_index: SearchStore | None = None,
    sync_state: SyncStore | None = None,
    archive_search: ArchiveSearchStore | None = None,
    rate_limiter: RateLimiter | None = None,
    global_limiter: GlobalLimiter | None = None,
    source: Callable[[CredentialSource], CredentialSource] | None = None,
    client_name: str | None = None,
    load_courses: bool = False,
    loading_limiter: RateLimiter | None = None,
) -> GiuServer:
    """A dev server on `fake_cms`. With a `file_reader` and no `file_access`, the
    file access records are kept on the reader's database, as `mcp-giu stdio` does.
    `source`, if given, wraps the dev credential source (to make it fail).
    `client_name` is the name of the AI app that calls. `load_courses` loads a course
    after it was opened (T163): wait for that with `call_and_load`."""
    if file_access is None and file_reader is not None:
        file_access = FileAccess(file_reader.engine, local_user=DEV_CACHE_USER_ID)
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": password,
        }
    )

    def pool_factory(dev_source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        wrapped = dev_source if source is None else source(dev_source)
        return SessionPool(
            wrapped,
            client_factory=client,
            rate_limiter=rate_limiter,
            global_limiter=global_limiter,
            loading_limiter=loading_limiter,
        )

    async def app() -> str | None:
        return client_name

    return create_dev_server(
        settings,
        pool_factory=pool_factory,
        file_reader=file_reader,
        cache=cache,
        file_access=file_access,
        history=history,
        search_index=search_index,
        sync_state=sync_state,
        archive_search=archive_search,
        client_name=app,
        load_courses=load_courses,
    )


def call(
    server: GiuServer, tool: str = "list_courses", **arguments: Any
) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


async def loading_done() -> None:
    """Wait until no course is being loaded (`CourseLoader`) in this event loop."""

    def loading() -> list[asyncio.Task[Any]]:
        return [
            task
            for task in asyncio.all_tasks()
            if getattr(task.get_coro(), "__qualname__", "") == "CourseLoader._run"
        ]

    while tasks := loading():
        await asyncio.wait(tasks, timeout=30)


def call_and_load(
    server: GiuServer, tool: str = "list_courses", **arguments: Any
) -> CallToolResult:
    """`call`, and the server keeps running until it loaded what the call opened."""

    async def run() -> CallToolResult:
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
            await loading_done()
            return result

    return asyncio.run(run())


def text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


class FakeCredentialSource:
    """The fake student's credentials, for any user ID."""

    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        pass


def fake_user(
    fake_cms: FakeCms,
    user_id: str = "user-1",
    *,
    cache: CacheStore | None = None,
    access: AccessStore | None = None,
    history: AnnouncementHistoryStore | None = None,
    search: SearchStore | None = None,
    refresh: bool = False,
    rate_limiter: RateLimiter | None = None,
    source: CredentialSource | None = None,
) -> UserContext:
    """A student whose CMS session goes to `fake_cms`."""

    def client(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(credentials.username, credentials.nt_hash, transport=fake_cms)

    return UserContext(
        user_id,
        SessionPool(
            source or FakeCredentialSource(),
            client_factory=client,
            rate_limiter=rate_limiter,
        ),
        cache=cache,
        access=access,
        history=history,
        search=search,
        refresh=refresh,
    )


class MemoryCache:
    """`UserCache` in memory, on a clock the test moves with `advance`."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        self.entries: dict[tuple[str, str], tuple[Json, datetime, datetime]] = {}

    def advance(self, by: timedelta) -> None:
        self.now += by

    def get(self, user_id: str, key: str) -> CacheEntry | None:
        found = self.entries.get((user_id, key))
        if found is None or found[2] <= self.now:
            return None
        payload, fetched_at, _ = found
        return CacheEntry(payload, self.now - fetched_at)

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None:
        self.entries[user_id, key] = (payload, self.now, self.now + ttl)


class MemoryAccess:
    """`FileAccess` in memory: the links recorded for each user."""

    def __init__(self) -> None:
        self.links: dict[str, dict[str, FileLink]] = {}

    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        self.links.setdefault(user_id, {}).update((link.url, link) for link in links)

    def has_access(self, user_id: str, url: str) -> bool:
        return url in self.links.get(user_id, {})

    def readable_by(self, user_id: str) -> ColumnElement[bool]:
        return files.c.url.in_(list(self.links.get(user_id, {})))

    def last_link(
        self,
        user_id: str,
        course_id: int,
        season_id: int,
        *,
        content_id: int | None = None,
        url: str | None = None,
    ) -> str | None:
        for link in reversed(self.links.get(user_id, {}).values()):
            named = link.content_id == content_id if url is None else link.url == url
            if named and (link.course_id, link.season_id) == (course_id, season_id):
                return link.url
        return None


@dataclass
class _Version:
    markdown: str
    seen_at: datetime
    diff: str | None
    shown: bool = False


class MemoryHistory:
    """`AnnouncementHistory` in memory, with the same diff, on a clock the test
    moves with `advance`."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        self.versions: dict[tuple[str, int, int], list[_Version]] = {}

    def advance(self, by: timedelta) -> None:
        self.now += by

    def record(
        self, user_id: str, course_id: int, season_id: int, markdown: str
    ) -> bool:
        versions = self.versions.setdefault((user_id, course_id, season_id), [])
        if versions and versions[-1].markdown == markdown:
            return False
        diff = diff_announcements(versions[-1].markdown, markdown) if versions else None
        versions.append(_Version(markdown, self.now, diff))
        return True

    def take_changes(
        self, user_id: str, course_id: int, season_id: int
    ) -> SinceLastLooked | None:
        versions = self.versions.get((user_id, course_id, season_id))
        if not versions:
            return None
        shown = [i for i, v in enumerate(versions) if v.shown]
        start = shown[-1] + 1 if shown else 0
        changes = [
            AnnouncementChange(v.seen_at, v.diff)
            for v in versions[start:]
            if v.diff is not None
        ]
        versions[-1].shown = True
        return SinceLastLooked(changes, first_look=not shown)


class MemorySearch:
    """`SearchIndex` in memory: each user's documents by key, and how many writes."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, SearchDoc]] = {}
        self.writes = 0
        self.searches: list[tuple[str, str, int | None, int]] = []

    def replace(self, user_id: str, scope: str, docs: Sequence[SearchDoc]) -> None:
        self.writes += 1
        mine = self.docs.setdefault(user_id, {})
        for key in [k for k in mine if k.startswith(scope)]:
            del mine[key]
        mine.update((doc.key, doc) for doc in docs)

    def add(
        self, user_id: str, docs: Sequence[SearchDoc], *, overwrite: bool = True
    ) -> None:
        self.writes += 1
        mine = self.docs.setdefault(user_id, {})
        for doc in docs:
            old = mine.get(doc.key)
            if old is None or overwrite:
                mine[doc.key] = doc

    def search(
        self,
        user_id: str,
        query: str,
        *,
        course_id: int | None = None,
        offset: int = 0,
        limit: int = HITS_PER_PAGE,
    ) -> SearchResults:
        """Documents whose title or body contains `query`, ignoring case, by key."""
        self.searches.append((user_id, query, course_id, offset))
        found = [
            doc
            for key, doc in sorted(self.docs.get(user_id, {}).items())
            if query.lower() in f"{doc.title} {doc.body}".lower()
            and (course_id is None or doc.ref.get("courseId") == course_id)
        ]
        hits = [
            SearchHit(
                kind=doc.kind,
                title=doc.title,
                snippet=doc.body,
                course_id=_int(doc.ref.get("courseId")),
                season_id=_int(doc.ref.get("seasonId")),
                content_id=_int(doc.ref.get("contentId")),
                notification_id=_int(doc.ref.get("notificationId")),
            )
            for doc in found[offset : offset + limit]
        ]
        coverage = SearchCoverage(0, [], 0, 0)
        return SearchResults(hits, len(found), coverage)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) else None


def page_requests(fake_cms: FakeCms) -> list[str]:
    return [r.url for r in fake_cms.requests if r.ntlm_message_type is None]
