"""`UserContext`: who is calling, and their CMS session.

Every tool call runs as the calling student. A tool receives a `UserContext`
and never takes a user ID as an argument (docs/engineering/security.md#isolation).
Dev mode (T011) and hosted mode (T056) build it the same way; only the
credential source behind the session pool differs.

`cached` reads through the caller's per-user cache (T041): every entry is keyed by
this user's ID, and `refresh` (a tool's `refresh: true`) skips every cached read
in the call and stores the fresh results.

`record_file_access` and `can_read_file` apply the file access rule (T042, D06):
a course page fetched with this user's session records its file links for them,
and a shared file is only read for a user with a record of its link.

`record_announcements` and `announcement_changes` keep the caller's announcement
history (T045): versions are stored only when this user's request fetched the page.

`index_course_page`, `index_notifications` and `index_notification` add what the
user just read from the CMS to their own full-text index (T043), and `search`
queries it (T044). Group chat is never indexed.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Protocol

import requests
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import ColumnElement, false
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.cms.background import BackgroundSession, CmsTurn
from giu_cms_mcp.cms.session_pool import Allowance, SessionPool
from giu_cms_mcp.parsers.course_page import CoursePage
from giu_cms_mcp.parsers.notification import NotificationDetail
from giu_cms_mcp.parsers.notifications import Notification
from giu_cms_mcp.portal.client import Selection
from giu_cms_mcp.store.access import FileLink
from giu_cms_mcp.store.announcements import SinceLastLooked
from giu_cms_mcp.store.archive import ArchiveKind
from giu_cms_mcp.store.archive_search import ArchiveResults, ArchiveScope
from giu_cms_mcp.store.cache import CacheEntry, Json
from giu_cms_mcp.store.search import (
    HITS_PER_PAGE,
    SearchDoc,
    SearchResults,
    course_page_docs,
    course_scope,
    notification_detail_doc,
    notification_docs,
)

logger = logging.getLogger(__name__)


class CacheStore(Protocol):
    """Where `UserContext.cached` keeps entries: `store.cache.UserCache` on Postgres,
    or a fake in tests. Synchronous; called in a worker thread."""

    def get(self, user_id: str, key: str) -> CacheEntry | None: ...

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None: ...


class AccessStore(Protocol):
    """Where the file access rule is kept: `store.access.FileAccess` on Postgres,
    or a fake in tests. Synchronous; called in a worker thread."""

    def record(self, user_id: str, links: Sequence[FileLink]) -> None: ...

    def has_access(self, user_id: str, url: str) -> bool: ...

    def readable_by(self, user_id: str) -> ColumnElement[bool]: ...

    def last_link(
        self,
        user_id: str,
        course_id: int,
        season_id: int,
        *,
        content_id: int | None = None,
        url: str | None = None,
    ) -> str | None: ...


class AnnouncementHistoryStore(Protocol):
    """Where the announcement history is kept: `store.announcements.AnnouncementHistory`
    on Postgres, or a fake in tests. Synchronous; called in a worker thread."""

    def record(
        self, user_id: str, course_id: int, season_id: int, markdown: str
    ) -> bool: ...

    def take_changes(
        self, user_id: str, course_id: int, season_id: int
    ) -> SinceLastLooked | None: ...


class SearchStore(Protocol):
    """Where the per-user full-text index is kept: `store.search.SearchIndex` on
    Postgres, or a fake in tests. Synchronous; called in a worker thread."""

    def replace(self, user_id: str, scope: str, docs: Sequence[SearchDoc]) -> None: ...

    def add(
        self, user_id: str, docs: Sequence[SearchDoc], *, overwrite: bool = True
    ) -> None: ...

    def search(
        self,
        user_id: str,
        query: str,
        *,
        course_id: int | None = None,
        offset: int = 0,
        limit: int = HITS_PER_PAGE,
    ) -> SearchResults: ...


class ArchiveSearchStore(Protocol):
    """Where the shared student archive is searched (T081):
    `store.archive_search.ArchiveSearch` on Postgres, or a fake in tests.
    Synchronous; called in a worker thread. The archive holds no personal data:
    what a caller may find is the `ArchiveScope` the tool passes (T081 Q1)."""

    def search(
        self,
        query: str,
        scope: ArchiveScope,
        *,
        kind: ArchiveKind | None = None,
        offset: int = 0,
        limit: int = HITS_PER_PAGE,
    ) -> ArchiveResults: ...


class GradeAccessStore(Protocol):
    """Whether a student turned grade access on (T093): `store.grade_access.GradeAccess`
    on Postgres, `LocalGradeAccess` in dev mode, or a fake in tests. Synchronous;
    called in a worker thread. Grade tools check it before any portal request."""

    def has_grade_access(self, user_id: str) -> bool: ...


@dataclass(frozen=True)
class Cached[T]:
    """A value from `UserContext.cached`."""

    value: T
    age: timedelta | None
    """How long ago the cached copy was fetched, or `None` if it was read from the
    CMS in this call. For `tools.output.compose(cached_age=...)`."""


class UserContext:
    """The calling user, access to their CMS session, their per-user cache, their
    file access records, their announcement history and their full-text index."""

    __slots__ = (
        "_access",
        "_background",
        "_cache",
        "_history",
        "_pool",
        "_refresh",
        "_search",
        "_user_id",
    )

    def __init__(
        self,
        user_id: str,
        pool: SessionPool,
        *,
        cache: CacheStore | None = None,
        access: AccessStore | None = None,
        history: AnnouncementHistoryStore | None = None,
        search: SearchStore | None = None,
        refresh: bool = False,
        background: BackgroundSession | None = None,
    ) -> None:
        """`background` sends this user's CMS requests as course loading's (T163):
        over the open session, behind the student's own requests."""
        self._user_id = user_id
        self._pool = pool
        self._cache = cache
        self._access = access
        self._history = history
        self._search = search
        self._refresh = refresh
        self._background = background

    @property
    def user_id(self) -> str:
        return self._user_id

    def refreshing(self) -> "UserContext":
        """This user with `refresh` on: for a lookup that missed on cached data
        and is worth one fresh read."""
        return UserContext(
            self._user_id,
            self._pool,
            cache=self._cache,
            access=self._access,
            history=self._history,
            search=self._search,
            refresh=True,
            background=self._background,
        )

    async def cached[T](
        self,
        key: str,
        ttl: timedelta,
        adapter: TypeAdapter[T],
        read: Callable[[], Awaitable[T]],
    ) -> Cached[T]:
        """This user's cached value for `key`, or `read()` stored for `ttl`.

        `adapter` turns the parsed value into JSON and back. Without a cache, or with
        `refresh`, `read()` always runs (and, with a cache, its result is stored). A
        cache that can't be reached, or an entry that no longer fits `adapter`, counts
        as a miss: the tool still answers from the CMS. Errors from `read()` pass
        through and nothing is stored.
        """
        cache = self._cache
        if cache is not None and not self._refresh:
            entry = await self._cache_get(cache, key)
            if entry is not None:
                try:
                    return Cached(adapter.validate_python(entry.payload), entry.age)
                except ValidationError:
                    logger.warning(
                        "cache_entry_unreadable", extra={"key_kind": _kind(key)}
                    )
        value = await read()
        if cache is not None:
            payload: Json = adapter.dump_python(value, mode="json")
            try:
                await asyncio.to_thread(cache.put, self._user_id, key, payload, ttl)
            except SQLAlchemyError as error:
                logger.warning(
                    "cache_unavailable", extra={"error_type": type(error).__name__}
                )
        return Cached(value, None)

    async def peek_cached[T](
        self, key: str, adapter: TypeAdapter[T]
    ) -> Cached[T] | None:
        """This user's cached value for `key`, or `None` without reading the CMS:
        no cache, no entry, or an entry that no longer fits `adapter`."""
        cache = self._cache
        if cache is None:
            return None
        entry = await self._cache_get(cache, key)
        if entry is None:
            return None
        try:
            return Cached(adapter.validate_python(entry.payload), entry.age)
        except ValidationError:
            return None

    async def _cache_get(self, cache: CacheStore, key: str) -> CacheEntry | None:
        try:
            return await asyncio.to_thread(cache.get, self._user_id, key)
        except SQLAlchemyError as error:
            logger.warning(
                "cache_unavailable", extra={"error_type": type(error).__name__}
            )
            return None

    async def record_file_access(self, links: Sequence[FileLink]) -> None:
        """Grant this user the files of `links`, seen in a course page just fetched
        from the CMS with their session (`store.access.file_links`).

        Without an access store this does nothing. A store that can't be reached
        is logged and skipped: the page is still returned, and its files stay
        unreadable until a later fetch records them.
        """
        access = self._access
        if access is None or not links:
            return
        try:
            await asyncio.to_thread(access.record, self._user_id, links)
        except SQLAlchemyError as error:
            logger.warning(
                "file_access_unavailable", extra={"error_type": type(error).__name__}
            )

    async def can_read_file(self, url: str) -> bool:
        """Whether this user may read the shared file at `url` (`/Uploads/...`):
        its link appeared in a course page fetched with their session. False
        without an access store."""
        access = self._access
        if access is None:
            return False
        return await asyncio.to_thread(access.has_access, self._user_id, url)

    def readable_files(self) -> ColumnElement[bool]:
        """The same rule as a SQL condition on `files`, for a query that returns the
        content of several shared files. False without an access store."""
        access = self._access
        return false() if access is None else access.readable_by(self._user_id)

    async def last_file_link(
        self,
        course_id: int,
        season_id: int,
        *,
        content_id: int | None = None,
        url: str | None = None,
    ) -> str | None:
        """The file link this user last saw on a course page for the content
        `content_id` or with this `url`, also when it is no longer there."""
        access = self._access
        if access is None:
            return None
        return await asyncio.to_thread(
            partial(access.last_link, content_id=content_id, url=url),
            self._user_id,
            course_id,
            season_id,
        )

    async def record_announcements(
        self, course_id: int, season_id: int, markdown: str
    ) -> None:
        """Store this user's version of a course's announcements block, just fetched
        from the CMS, if it changed (with the diff from their previous version).

        Does nothing without a history store; a database failure is logged and the
        call goes on.
        """
        history = self._history
        if history is None:
            return
        try:
            await asyncio.to_thread(
                history.record, self._user_id, course_id, season_id, markdown
            )
        except SQLAlchemyError as error:
            logger.warning(
                "announcement_history_unavailable",
                extra={"error_type": type(error).__name__},
            )

    async def announcement_changes(
        self, course_id: int, season_id: int
    ) -> SinceLastLooked | None:
        """What changed in a course's announcements since this user last saw them,
        marking the current version as shown. `None` without a history store, when
        nothing is stored yet, or when the database can't be reached."""
        history = self._history
        if history is None:
            return None
        try:
            return await asyncio.to_thread(
                history.take_changes, self._user_id, course_id, season_id
            )
        except SQLAlchemyError as error:
            logger.warning(
                "announcement_history_unavailable",
                extra={"error_type": type(error).__name__},
            )
            return None

    async def index_course_page(self, page: CoursePage) -> None:
        """Index a course page just read from the CMS for this user: its
        announcements and items replace what was indexed for that page before."""
        scope = course_scope(page.course_id, page.season_id)
        await self._index(
            lambda s: s.replace(self._user_id, scope, course_page_docs(page))
        )

    async def index_notifications(self, feed: Sequence[Notification]) -> None:
        """Index the notifications feed just read from the CMS for this user. A
        notification whose detail page was indexed keeps its details."""
        docs = notification_docs(feed)
        if docs:
            await self._index(lambda s: s.add(self._user_id, docs, overwrite=False))

    async def index_notification(self, detail: NotificationDetail) -> None:
        """Index one notification's detail page just read from the CMS for this user."""
        doc = notification_detail_doc(detail)
        await self._index(lambda s: s.add(self._user_id, [doc]))

    async def _index(self, write: Callable[[SearchStore], None]) -> None:
        """Run `write` on the search index in a thread. Without an index this does
        nothing; one that can't be reached is logged and skipped, so the tool still
        answers and the page is indexed on a later read."""
        search = self._search
        if search is None:
            return
        try:
            await asyncio.to_thread(write, search)
        except SQLAlchemyError as error:
            logger.warning(
                "search_index_unavailable", extra={"error_type": type(error).__name__}
            )

    async def search(
        self, query: str, *, course_id: int | None = None, offset: int = 0
    ) -> SearchResults | None:
        """This user's search hits for `query` (`store.search.SearchIndex.search`):
        `HITS_PER_PAGE` of them from `offset`, only from their own documents and the
        files they may read. None without a search index."""
        search = self._search
        if search is None:
            return None
        return await asyncio.to_thread(
            search.search,
            self._user_id,
            query,
            course_id=course_id,
            offset=offset,
            limit=HITS_PER_PAGE,
        )

    async def cms_get(
        self,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
        allowance: Allowance | None = None,
    ) -> requests.Response:
        """GET `path` on the CMS with this user's session.

        Raises `CmsAuthError` when the CMS rejects the user's credentials,
        `RateLimitedError` when the user is over the per-user rate limit and the
        tool call can't wait for it (T143), `CmsPausedError` while the kill switch
        is on, and `NotFound` when the page doesn't exist (the CMS's error page).
        With `stream` (file downloads), the caller reads the body and closes the
        response. `allowance` comes from `cms_allowance`.
        """
        if self._background is not None:
            async with self._background.turn() as turn:
                if allowance is None:
                    self._pool.take_request(self._user_id)
                return await turn.get(
                    path,
                    allow_redirects=allow_redirects,
                    stream=stream,
                    allowance=allowance,
                )
        return await self._pool.get(
            self._user_id,
            path,
            allow_redirects=allow_redirects,
            stream=stream,
            allowance=allowance,
        )

    def cms_allowance(self) -> AbstractAsyncContextManager[Allowance]:
        """Take one CMS request from the user's rate limit for a `cms_get` in the
        block (`SessionPool.allowance`), for a caller that must not wait later."""
        return self._pool.allowance(self._user_id)

    def loading_allowance(self) -> AbstractAsyncContextManager[Allowance]:
        """`cms_allowance` for a file of a whole course being loaded (T163), from the
        allowance kept for that (`SessionPool.loading_allowance`)."""
        return self._pool.loading_allowance(self._user_id)

    def cms_turn(self) -> AbstractAsyncContextManager[CmsTurn]:
        """The user's CMS connection for one request whose body is read in the block
        (a file download)."""
        if self._background is not None:
            return self._background.turn()
        return self._pool.turn(self._user_id)

    async def portal_get(self, path: str) -> requests.Response:
        """GET `path` on the student portal with this user's portal session (T088).

        Returns the page (HTTP 200); the caller reads `.text` and closes it.
        Raises `PortalServiceClosed` (with the portal's `reason`) when the
        service is closed, `PortalAuthError` when the portal refused the login
        (no portal request until they reconnect; the vault is kept), `RateLimitedError`,
        `CmsPausedError` while the kill switch or the portal switch is on,
        `PortalUnavailableError` when the portal doesn't answer, and
        `BlockedPortalRequestError` for a page off the portal allow-list.
        `tools.output.portal_errors` turns these into tool errors.
        """
        return await self._pool.portal_get(self._user_id, path)

    async def portal_select(self, path: str, *steps: Selection) -> requests.Response:
        """Choose dropdown values on a portal page with this user's session (T096).

        Each step is `(target, value or chooser)`, for example
        `("DDL_Courses", "123456")`; chained dropdowns are passed in order. GETs
        the page (or, on some pages, uses the one read less than a minute ago),
        then posts back each choice (`PortalClient.select_steps`); returns the
        last answer. Raises like `portal_get`, plus
        `PortalSelectionError` (the value isn't offered; `.options` lists what
        is) and `PortalSelectionLocked` (the dropdown is disabled), before
        anything is posted.
        """
        return await self._pool.portal_select(self._user_id, path, steps)

    async def cms_post(
        self, path: str, json_body: Mapping[str, object]
    ) -> requests.Response:
        """POST `json_body` as JSON to `path` with this user's session.

        Only the group chat's read PageMethods pass the allow-list (D08). Raises
        like `cms_get`.
        """
        return await self._pool.post(self._user_id, path, json_body)

    def cms_requests_available(self) -> int:
        """How many CMS requests this user's rate limit allows now, without using
        any up: background-like work such as `sync` (T049) keeps some for the
        student's own calls."""
        return self._pool.available_requests(self._user_id)

    def __repr__(self) -> str:
        return f"UserContext(user_id={self._user_id!r})"


def _kind(key: str) -> str:
    """The key without its IDs (`course:2617:70` -> `course`), safe to log."""
    return key.partition(":")[0]
