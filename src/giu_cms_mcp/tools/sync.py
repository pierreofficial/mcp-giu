"""`sync` (T049, P05 R6, R7, R10, R11): pre-fetch the student's course pages, and
with `include_files` their files, so search covers everything.

By default a sync covers the active courses of the current season, pages only;
`course` or `season` narrow or move it, and `include_files: true` also downloads
each page's files (never videos) for the worker to read and index. A course page
is read through the per-user cache like `get_course`, so it records its file
links (T042), announcements (T045) and search documents (T043) for the caller.

The `sync` call works for up to `SYNC_SECONDS`. The rest is done by the course loader
(`giu_cms_mcp.loading`, T163), which continues a paused sync (`continue_sync`) for a
short time after each tool call of the student, over the CMS session they already have:
no credential, vault key or NT hash is held for it. Without the loader, or with its
switch on, a paused sync continues when `sync` is called again.

Where it stopped is kept in `sync_state` (`store.sync`): the course, not the file.
The files to download are always the page's links minus the stored files, so a file added
or removed meanwhile, or a restart, changes nothing. A sync also pauses when the CMS
session ends, the CMS doesn't answer, the kill switch is on, the allowance for files is
used up, or only `RESERVED_REQUESTS` or fewer requests are left for the next page.

Calling `sync` again with the same scope continues a paused sync, or only shows
the progress of one that finished within `COURSE_PAGE_TTL`; a finished sync
older than that, or another scope, starts over.
"""

import asyncio
import logging
import time
import weakref
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from contextlib import nullcontext
from dataclasses import replace
from typing import Any

import requests
from mcp.server.mcpserver import Context

from giu_cms_mcp.cms.background import NoTimeLeft
from giu_cms_mcp.cms.client import CmsAuthError, CmsSessionEnded
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.kill_switch import CmsPausedError
from giu_cms_mcp.cms.rate_budget import RateBudgetUnavailable
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.cms.session_pool import ReconnectRequired
from giu_cms_mcp.loading import RESERVED_REQUESTS, load_next, loadable_links
from giu_cms_mcp.parsers.course_page import CoursePage
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.cache import COURSE_PAGE_TTL, utc_now
from giu_cms_mcp.store.download import VIDEO_EXTENSIONS, file_extension
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.sync import (
    FileStatus,
    PauseReason,
    SyncCourse,
    SyncPosition,
    SyncScope,
    SyncState,
    SyncStore,
)
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import (
    SEE_COURSES,
    read_all_courses,
    resolve_course,
)
from giu_cms_mcp.tools.courses import read_sync_page, sync_course
from giu_cms_mcp.tools.output import (
    Markdown,
    code,
    compose,
    heading,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import UserContext

logger = logging.getLogger(__name__)

SYNC_SECONDS = 20.0
"""How long one `sync` call works before it returns its progress."""

_PAUSED_BECAUSE: dict[PauseReason, str] = {
    "time": "this call's time for syncing is up",
    "session": "the CMS session ended",
    "rate_limited": "this minute's CMS requests for it are used up",
    "cms_paused": "the service is paused and isn't contacting the CMS",
    "cms_unavailable": "the CMS didn't answer",
}

# One sync at a time per user, in this process. A lock is dropped once unused.
_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def register(server: GiuServer) -> None:
    """Add the `sync` tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def sync(
        ctx: Context[ServerState, Any],
        course: str | int | None = None,
        season: str | int | None = None,
        include_files: bool = False,
    ) -> str:
        """Pre-fetch the student's courses so search covers all of them, and
        show the sync's progress.

        By default syncs every active course of the current season: each
        course page, its announcements and items. `course` (a code, part of a
        name or a courseId) syncs one course; `season` ("current" or a
        seasonId such as 70) syncs that season's courses. include_files: true
        also downloads every course file (never videos) so their text becomes
        searchable; this takes longer. Only call this when the student asks to
        sync or to search everything.

        A sync works for a short while in each call, then pauses and goes on
        after the reply and the student's next ones. Call sync again with the same
        arguments to see progress (it doesn't start the work again). Returns a
        table of the courses with their page and file progress, and whether
        the sync is done or paused.
        """
        state = ctx.request_context.lifespan_context
        store = state.sync_state
        if store is None:
            raise tool_error("unsupported", "Syncing isn't set up on this server.")
        if include_files and state.file_reader is None:
            raise tool_error(
                "unsupported",
                "Reading files isn't set up on this server, so sync can't fetch "
                "files. Call sync without include_files.",
            )
        user = user_context(ctx)
        scope = await _scope(user, course, season, include_files)
        again = _again(course, season, include_files)
        loader = state.loader
        with loader.held(user.user_id) if loader is not None else nullcontext():
            # As one of the student's own requests, so that the loader gives up the lock
            # even while it waits for a slow file.
            own = state.pool.traffic(user.user_id).own_request()
            async with own, _lock(user.user_id):
                saved = await asyncio.to_thread(store.load, user.user_id)
                if saved is not None and saved.scope.same_as(scope) and _ongoing(saved):
                    current = saved
                else:
                    current = SyncState(scope, SyncPosition(), "paused")
                    await asyncio.to_thread(store.save, user.user_id, current)
                if current.status == "paused":
                    deadline = time.monotonic() + SYNC_SECONDS

                    async def stop() -> bool:
                        return time.monotonic() >= deadline

                    current = await run_sync(
                        user,
                        store,
                        state.file_reader,
                        current,
                        stop=stop,
                    )
                statuses = await asyncio.to_thread(
                    store.file_statuses, user.user_id, current.scope.courses
                )
        return format_progress(current, statuses, again)


async def continue_sync(
    user: UserContext,
    store: SyncStore,
    reader: FileReader | None,
    *,
    stop: Callable[[], Awaitable[bool]],
) -> None:
    """Continue the user's paused sync until `stop`, for the course loader. Does nothing
    without a paused sync, or while one runs."""
    lock = _lock(user.user_id)
    if lock.locked():
        return
    async with lock:
        saved = await asyncio.to_thread(store.load, user.user_id)
        if saved is not None and saved.status == "paused":
            await run_sync(user, store, reader, saved, stop=stop)


async def run_sync(
    user: UserContext,
    store: SyncStore,
    reader: FileReader | None,
    state: SyncState,
    *,
    stop: Callable[[], Awaitable[bool]],
) -> SyncState:
    """Run `state` from its position until `stop` (at least one step), saving the
    position when it changes. Returns the saved state: `done`, or `paused` with the
    reason it stopped."""
    courses = state.scope.courses
    files = state.scope.include_files and reader is not None
    pages: dict[tuple[int, int], CoursePage] = {}
    position = replace(state.position, reason=None)
    reason: PauseReason | None = None
    first = True
    while position.course < len(courses):
        if not first and await stop():
            reason = "time"
            break
        first = False
        course = courses[position.course]
        if (course.course_id, course.season_id) not in pages and (
            user.cms_requests_available() <= RESERVED_REQUESTS
        ):
            reason = "rate_limited"
            break
        before = position
        try:
            position = await _step(
                user, reader if files else None, courses, position, pages
            )
        except (CmsAuthError, CmsSessionEnded, ReconnectRequired):
            reason = "session"
        except RateLimitedError:
            reason = "rate_limited"
        except CmsPausedError:
            reason = "cms_paused"
        except NoTimeLeft:
            reason = "time"
        except (requests.RequestException, RateBudgetUnavailable):
            reason = "cms_unavailable"
        if reason is not None:
            break
        if position != before and position.course < len(courses):
            await asyncio.to_thread(store.save, user.user_id, state.at(position))
    if reason is None:
        final = state.at(position, "done")
    else:
        final = state.at(replace(position, reason=reason))
    await asyncio.to_thread(store.save, user.user_id, final)
    return final


async def _step(
    user: UserContext,
    reader: FileReader | None,
    courses: Sequence[SyncCourse],
    position: SyncPosition,
    pages: dict[tuple[int, int], CoursePage],
) -> SyncPosition:
    """Fetch the course page at `position`, or one of its files; the position after."""
    course = courses[position.course]
    next_course = SyncPosition(course=position.course + 1, skipped=position.skipped)
    try:
        page = await _page(user, course, pages)
    except NotFound:
        return replace(next_course, skipped=position.skipped + 1)
    except LayoutChanged as error:
        logger.error("cms_layout_changed", extra={"page": error.page})
        return replace(next_course, skipped=position.skipped + 1)
    if reader is None:
        return next_course
    if position.file is None:
        urls = [link.url for link in loadable_links(page)]
        await asyncio.to_thread(reader.downloader.retry_failed, urls)
        # 0 for the whole file stage: the versions before T163 kept a list index here.
        return replace(position, file=0)
    if (await load_next(user, reader, page)).more:
        return position
    urls = [link.url for link in loadable_links(page)]
    stored = await reader.stored_files(urls)
    return replace(next_course, skipped=position.skipped + len(urls) - len(stored))


async def _page(
    user: UserContext, course: SyncCourse, pages: dict[tuple[int, int], CoursePage]
) -> CoursePage:
    """The course page, read once per slice (through the per-user cache)."""
    key = (course.course_id, course.season_id)
    found = pages.get(key)
    if found is None:
        found = await read_sync_page(user, course)
        pages[key] = found
    return found


def _lock(user_id: str) -> asyncio.Lock:
    lock = _locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[user_id] = lock
    return lock


def _ongoing(saved: SyncState) -> bool:
    """A saved sync to continue or show rather than start again."""
    if saved.status == "paused":
        return True
    return saved.updated_at is not None and (
        utc_now() - saved.updated_at < COURSE_PAGE_TTL
    )


async def _scope(
    user: UserContext,
    course: str | int | None,
    season: str | int | None,
    include_files: bool,
) -> SyncScope:
    if course is not None:
        resolved = await resolve_course(user, course, season)
        chosen = [sync_course(resolved.course, resolved.season)]
    else:
        wanted = _season(season)
        seasons = (await read_all_courses(user)).value
        if wanted == "current":
            picked = [s for s in seasons if s.current]
            if not picked:
                raise tool_error(
                    "not_found",
                    "The CMS doesn't mark any of your seasons as current. Give a "
                    f"seasonId. {SEE_COURSES}",
                )
        else:
            picked = [s for s in seasons if s.season_id == wanted]
            if not picked:
                raise tool_error(
                    "not_found",
                    f"You have no courses in season {wanted}. {SEE_COURSES}",
                )
        chosen = [
            sync_course(c, s)
            for s in sorted(picked, key=lambda s: -s.season_id)
            for c in s.courses
            if c.active
        ]
        if not chosen:
            raise tool_error(
                "not_found", f"You have no active courses to sync there. {SEE_COURSES}"
            )
    return SyncScope(tuple(chosen), include_files)


def _season(season: str | int | None) -> int | str:
    if season is None:
        return "current"
    if isinstance(season, str):
        word = season.strip().casefold()
        if word == "current":
            return "current"
        if word.isascii() and word.isdigit():
            season = int(word)
    if isinstance(season, int) and not isinstance(season, bool) and season > 0:
        return season
    raise tool_error(
        "not_found",
        'season must be "current" or a seasonId (a number such as 70), or left out '
        f"to sync the current season. {SEE_COURSES}",
    )


def _again(
    course: str | int | None, season: str | int | None, include_files: bool
) -> str:
    """The call that shows this sync's progress."""
    arguments: dict[str, str | int | bool] = {}
    if course is not None:
        arguments["course"] = course
    if season is not None:
        arguments["season"] = season
    if include_files:
        arguments["include_files"] = True
    return tool_call("sync", **arguments)


def format_progress(
    state: SyncState, statuses: Sequence[FileStatus], again: str
) -> str:
    """The sync's progress: a table of its courses, totals and its status line."""
    scope = state.scope
    position = state.position
    done = state.status == "done"
    found = [s for s in statuses if file_extension(s.url) not in VIDEO_EXTENSIONS]
    headers = ["Course", "courseId", "seasonId", "Page"]
    if scope.include_files:
        headers.append("Files")
    rows: list[list[str | int]] = []
    for index, course in enumerate(scope.courses):
        row: list[str | int] = [
            f"{course.code} \N{EN DASH} {course.name}",
            course.course_id,
            course.season_id,
            _page_cell(index, position, done),
        ]
        if scope.include_files:
            row.append(
                _files_cell(
                    [
                        s
                        for s in found
                        if (s.course_id, s.season_id)
                        == (course.course_id, course.season_id)
                    ]
                )
            )
        rows.append(row)
    pages_done = len(scope.courses) if done else position.course
    totals = f"{pages_done} of {len(scope.courses)} course pages fetched."
    if scope.include_files:
        counts = Counter(_file_state(s) for s in found)
        totals += f" {counts['searchable']} of {len(found)} files searchable."
    else:
        totals += (
            f" {_files(len(found))} found; call "
            f"{code(_with_files(again))} to make their text searchable too."
        )
    if position.skipped:
        totals += (
            f" {position.skipped} skipped (not on the CMS, too large or not "
            "downloadable)."
        )
    return compose(
        heading("Sync: done" if done else "Sync: paused"),
        table(headers, rows),
        totals,
        _status_line(state, found, again),
    )


def _page_cell(index: int, position: SyncPosition, done: bool) -> str:
    if done or index < position.course:
        return "fetched"
    if index == position.course:
        return "fetched" if position.file is not None else "next"
    return "waiting"


def _file_state(status: FileStatus) -> str:
    if status.status == "ready":
        return "searchable"
    if status.status in ("queued", "processing"):
        return "being read"
    if status.status == "failed":
        return "can't be read"
    return "not downloaded"


def _files_cell(statuses: Sequence[FileStatus]) -> str:
    if not statuses:
        return "none"
    counts = Counter(_file_state(s) for s in statuses)
    parts = [
        f"{counts[name]} {name}"
        for name in ("searchable", "being read", "not downloaded", "can't be read")
        if counts[name]
    ]
    return f"{len(statuses)}: " + ", ".join(parts)


def _status_line(state: SyncState, found: Sequence[FileStatus], again: str) -> Markdown:
    if state.status == "paused":
        reason = state.position.reason or "time"
        return Markdown(
            f"_Paused because {_PAUSED_BECAUSE[reason]}. It goes on for a "
            "short while after this reply and after your next tool calls; call "
            f"{code(again)} again to see progress._"
        )
    if not state.scope.include_files:
        return Markdown("_Done: search now covers these course pages._")
    reading = sum(1 for s in found if _file_state(s) == "being read")
    if reading:
        files = "1 file is" if reading == 1 else f"{reading} files are"
        return Markdown(
            f"_Done fetching. {files} still being read and become searchable "
            f"shortly; call {code(again)} again to see progress._"
        )
    return Markdown("_Done: search now covers these courses and their files._")


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count} files"


def _with_files(again: str) -> str:
    if again.endswith("()"):
        return again[:-1] + "include_files=true)"
    return again[:-1] + ", include_files=true)"
