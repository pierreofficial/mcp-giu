"""Loading a whole course after a student opens it (T163, P05 R10).

Opening a course (`get_course`, `outline`, `read_file`, `view_page`, or `search` with a
`course`) answers as before. After the reply, `CourseLoader` downloads the files of that
course that aren't stored yet, for `LOADING_SECONDS` after the student's last call, over
the CMS session that is already open for them (`cms.background`). What is left waits for
their next call. A paused `sync` continues in the same way, after the opened courses.

What to load is always "the links on the course page minus the stored files", worked out
again before every file. So a new file, a restart or a classmate loading the same course
needs no handling of its own.

The student's own requests always go first, and nothing here can fail a tool call: every
error ends the loading, which the student's next call starts again.
"""

import asyncio
import contextlib
import contextvars
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import requests

from giu_cms_mcp.cms.background import (
    BackgroundSession,
    NoTimeLeft,
    StudentWaiting,
)
from giu_cms_mcp.cms.client import CmsAuthError, CmsSessionEnded
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.kill_switch import CmsPausedError
from giu_cms_mcp.cms.rate_budget import RateBudgetUnavailable
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.cms.session_pool import SessionPool
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.store.access import FileLink, file_links
from giu_cms_mcp.store.download import (
    VIDEO_EXTENSIONS,
    FileBusy,
    FileDownloadError,
    LargeFilePutOff,
    file_extension,
)
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.settings import COURSE_LOADING_PAUSED, read_flag
from giu_cms_mcp.store.sync import SyncCourse, SyncStore
from giu_cms_mcp.user_context import UserContext

logger = logging.getLogger(__name__)

LOADING_SECONDS = 30.0
"""How long after the student's last call a file download may still start."""
PAGE_REREAD_SECONDS = 120.0
"""An opened course's page is read again after the reply when its copy is older."""
RESERVED_REQUESTS = 4
"""CMS requests of the student's rate limit that loading and `sync` leave them."""
MAX_NOTED_COURSES = 5
"""Opened courses kept per student until they are loaded, the newest first."""
IDLE_SECONDS = 3600.0
"""Courses a student opened longer ago than this are forgotten."""
BUSY_SECONDS = 0.2
"""How often to look whether a file somebody else is downloading is there."""
CLOSEST_FILES = 3
"""Files that match the student's question and are read before all others."""
CROWD = 10
"""With more students' loadings than this running, they share the few requests a second
so thinly that a search doesn't wait for a file."""
CLOSE_SECONDS = 2.0
"""How long a stopping server waits for the loadings it cancelled."""

_WORD = re.compile(r"[^\W_]+")

# Files to load -----------------------------------------------------------------


def loadable_links(page: CoursePage) -> list[FileLink]:
    """The page's file links loading downloads: every one but videos."""
    return [
        link
        for link in file_links(page)
        if file_extension(link.url) not in VIDEO_EXTENSIONS
        and "?" not in link.url
        and "#" not in link.url
    ]


def _words(text: str) -> set[str]:
    """The words of `text`, without case and a plural s."""
    words = {word.casefold() for word in _WORD.findall(text)}
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


def closeness(page: CoursePage, query: str) -> dict[str, float]:
    """How well each file of `page` matches `query` by its item's title, description
    and file name: only files that share a word most others don't have."""
    asked = _words(query)
    if not asked:
        return {}
    items = items_by_url(page)
    found = {
        link.url: _words(
            f"{items[link.url].title} {items[link.url].description} "
            f"{link.url.rsplit('/', 1)[-1]}"
        )
        for link in loadable_links(page)
    }
    counts = Counter(word for words in found.values() for word in words & asked)
    common = max(1, len(found) // 4)
    scores = {
        url: sum(1 / counts[w] for w in words & asked if counts[w] <= common)
        for url, words in found.items()
    }
    return {url: score for url, score in scores.items() if score}


def closest_files(page: CoursePage, query: str) -> list[str]:
    """The `CLOSEST_FILES` that match `query` best, best first."""
    scores = closeness(page, query)
    return sorted(scores, key=lambda url: -scores[url])[:CLOSEST_FILES]


def items_by_url(page: CoursePage) -> dict[str, ContentItem]:
    """The first item of each file link."""
    found: dict[str, ContentItem] = {}
    for week in page.weeks:
        for item in week.items:
            if item.file_url is not None:
                found.setdefault(item.file_url, item)
    return found


@dataclass(frozen=True)
class Loaded:
    """What `load_next` did."""

    more: bool = True
    """There may be more files to load."""
    downloaded: bool = False
    failed: bool = False


async def load_next(
    user: UserContext,
    reader: FileReader,
    page: CoursePage,
    *,
    query: str = "",
    after: int | None = None,
) -> Loaded:
    """Download the next file of `page` that isn't stored.

    `query` is what the student asked, `after` the contentId of the file they opened
    last: files close to it come first. Large files come last. A file that can't be
    downloaded is a result; what else the CMS raises is raised.
    """
    links = loadable_links(page)
    stored = await reader.stored_files([link.url for link in links])
    downloader = reader.downloader
    missing = [
        link
        for link in links
        if link.url not in stored and downloader.may_load(link.url)
    ]
    free = [link for link in missing if not downloader.is_busy(link.url)]
    if not free:
        if missing:
            await asyncio.sleep(BUSY_SECONDS)
        return Loaded(more=bool(missing))
    scores = closeness(page, query)
    closest = closest_files(page, query)
    ids = [link.content_id for link in links]
    start = ids.index(after) + 1 if after in ids else 0
    place = {url: n for n, url in enumerate(link.url for link in links)}

    def order(link: FileLink) -> tuple[bool, float, int]:
        return (
            downloader.is_large(link.url) and link.url not in closest,
            -scores.get(link.url, 0.0),
            (place[link.url] - start) % len(links),
        )

    chosen = min(free, key=order)
    asked = chosen.url in closest
    put_off = len(free) > 1 and not asked and not downloader.is_large(chosen.url)
    try:
        file = await downloader.load_file(
            user, chosen.url, asked=asked, put_off_large=put_off
        )
    except (FileBusy, LargeFilePutOff):
        return Loaded()
    except FileDownloadError:
        return Loaded(failed=True)
    return Loaded(downloaded=file.downloaded)


# The loader ----------------------------------------------------------------------


@dataclass(eq=False)
class _Opened:
    """A course the student opened that may have files to load."""

    course: SyncCourse
    query: str = ""
    after: int | None = None
    page: CoursePage | None = None
    """The page, during one run."""


@dataclass
class _Student:
    opened: list[_Opened] = field(default_factory=list)
    """The newest first."""
    last_call: float = 0.0
    held: int = 0
    """`sync` calls running now: loading stops for them."""
    task: "asyncio.Task[None] | None" = None

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


type UserFactory = Callable[[str, BackgroundSession], UserContext]
"""The `UserContext` of a student whose CMS requests go over the given session."""


class CourseLoader:
    """Loads the courses students open, one task per student, after the replies."""

    def __init__(
        self,
        pool: SessionPool,
        reader: FileReader,
        new_user: UserFactory,
        *,
        sync_state: SyncStore | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pool = pool
        self._reader = reader
        self._new_user = new_user
        self._sync_state = sync_state
        self._clock = clock
        self._students: dict[str, _Student] = {}
        self._closed = False

    def opened(
        self,
        user_id: str,
        course: SyncCourse,
        *,
        query: str = "",
        content_id: int | None = None,
    ) -> None:
        """Note that the student opened `course`; `wake` then loads it."""
        now = self._clock()
        self._forget_idle(now)
        student = self._students.setdefault(user_id, _Student())
        student.last_call = now
        key = (course.course_id, course.season_id)
        for noted in student.opened:
            if (noted.course.course_id, noted.course.season_id) == key:
                query = query or noted.query
                content_id = noted.after if content_id is None else content_id
                student.opened.remove(noted)
                break
        student.opened.insert(0, _Opened(course, query, content_id))
        del student.opened[MAX_NOTED_COURSES:]

    def running(self, user_id: str) -> bool:
        """Whether files are being loaded for the student now."""
        student = self._students.get(user_id)
        return student is not None and student.running

    def crowded(self) -> bool:
        """Whether so many loadings run that one student's files come slowly."""
        return sum(s.running for s in self._students.values()) > CROWD

    async def paused(self) -> bool:
        """Whether the off switch is on (`mcp-giu kill-switch --loading on`)."""
        return await asyncio.to_thread(
            read_flag, self._reader.engine, COURSE_LOADING_PAUSED
        )

    async def wake(self, user_id: str) -> None:
        """Load for `LOADING_SECONDS` from now what the student opened, and continue
        their paused sync. Called in the student's call; never raises."""
        student = self._students.get(user_id)
        if student is None:
            if self._sync_state is None:
                return
            student = self._students.setdefault(user_id, _Student())
        student.last_call = self._clock()
        if self._closed or student.held or student.running:
            return
        if student.opened and not self._pool.has_session(user_id):
            # A cached reply after a restart needed no session. Their credentials can
            # only be read during the call; this sends nothing, and the login comes
            # with the first background request, after the reply.
            try:
                await self._pool.session(user_id)
            except Exception as error:  # noqa: BLE001 - their reply is already made
                _log_error("course_loading_no_session", error)
                return
            if student.running or self._closed:
                return
        # A clean context: the call's request, its budget for waiting and its token
        # end with the call.
        student.task = asyncio.create_task(
            self._run(user_id, student), context=contextvars.Context()
        )

    @contextlib.contextmanager
    def held(self, user_id: str) -> Iterator[None]:
        """Stop the student's loading while the block does it itself (`sync`)."""
        student = self._students.setdefault(user_id, _Student())
        student.held += 1
        try:
            yield
        finally:
            student.held -= 1

    async def close(self) -> None:
        """Stop every loading. What is stored stays."""
        self._closed = True
        tasks = [s.task for s in self._students.values() if s.task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=CLOSE_SECONDS)

    def _forget_idle(self, now: float) -> None:
        idle = [
            user_id
            for user_id, student in self._students.items()
            if now - student.last_call > IDLE_SECONDS
            and not student.running
            and not student.held
        ]
        for user_id in idle:
            del self._students[user_id]

    # One student's run

    async def _run(self, user_id: str, student: _Student) -> None:
        started = self._clock()
        done: Counter[str] = Counter()
        reason = "error"
        try:
            reason = await self._load(user_id, student, done)
        except (CmsSessionEnded, CmsAuthError):
            reason = "session"
        except RateLimitedError:
            reason = "rate_limited"
        except CmsPausedError:
            reason = "cms_paused"
        except NoTimeLeft:
            reason = "time"
        except (requests.RequestException, RateBudgetUnavailable):
            reason = "cms_unavailable"
        except asyncio.CancelledError:
            reason = "stopped"
            raise
        except Exception as error:  # noqa: BLE001 - never reaches the student
            _log_error("course_loading_failed", error)
        finally:
            for noted in student.opened:
                noted.page = None
            if any(done.values()) or reason not in ("done", "paused", "held"):
                logger.info(
                    "course_loading",
                    extra={
                        "files": done["files"],
                        "failed": done["failed"],
                        "reason": reason,
                        "duration_ms": round((self._clock() - started) * 1000),
                    },
                )

    async def _load(self, user_id: str, student: _Student, done: Counter[str]) -> str:
        session = self._pool.background(user_id)

        def seconds_left() -> float:
            return student.last_call + LOADING_SECONDS - self._clock()

        session.seconds_left = seconds_left
        user = self._new_user(user_id, session)
        synced = False
        while True:
            if student.held:
                return "held"
            if seconds_left() <= 0:
                return "time"
            if await self.paused():
                return "paused"
            try:
                if student.opened:
                    await self._step(user, student, done)
                elif synced:
                    return "done"
                else:
                    synced = await self._sync(user, student)
            except StudentWaiting:
                traffic = self._pool.traffic(user_id)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        traffic.clear.wait(), max(seconds_left(), 0.0)
                    )

    async def _step(
        self, user: UserContext, student: _Student, done: Counter[str]
    ) -> None:
        """One file of the course opened last, or its page."""
        noted = student.opened[0]
        if noted.page is None:
            noted.page = await self._current_page(user, noted.course)
            if noted.page is None:
                _drop(student, noted)
                return
            urls = [link.url for link in loadable_links(noted.page)]
            await asyncio.to_thread(self._reader.downloader.retry_failed, urls)
        loaded = await load_next(
            user, self._reader, noted.page, query=noted.query, after=noted.after
        )
        done["files"] += loaded.downloaded
        done["failed"] += loaded.failed
        if not loaded.more:
            _drop(student, noted)

    async def _current_page(
        self, user: UserContext, course: SyncCourse
    ) -> CoursePage | None:
        """The course's page: from the student's cache, read again when the copy is
        older than `PAGE_REREAD_SECONDS`. A page that can't be read again changes
        nothing: the copy is used."""
        from giu_cms_mcp.tools.courses import peek_sync_page, read_sync_page

        cached = await peek_sync_page(user, course)
        if cached is not None and (
            cached.age is None
            or cached.age.total_seconds() <= PAGE_REREAD_SECONDS
            or user.cms_requests_available() <= RESERVED_REQUESTS
        ):
            return cached.value
        try:
            return await read_sync_page(user.refreshing(), course)
        except (NotFound, LayoutChanged) as error:
            if isinstance(error, LayoutChanged):
                logger.error("cms_layout_changed", extra={"page": error.page})
            return None if cached is None else cached.value

    async def _sync(self, user: UserContext, student: _Student) -> bool:
        """Continue the student's paused sync until a course is opened. Returns
        whether there is nothing left to do."""
        from giu_cms_mcp.tools.sync import continue_sync

        if self._sync_state is None:
            return True

        async def stop() -> bool:
            return (
                bool(student.opened)
                or student.held > 0
                or self._clock() >= student.last_call + LOADING_SECONDS
                or await self.paused()
            )

        await continue_sync(
            user,
            self._sync_state,
            self._reader,
            stop=stop,
        )
        return not student.opened


def _drop(student: _Student, noted: _Opened) -> None:
    """Nothing left to load for `noted`, unless it was opened again meanwhile."""
    with contextlib.suppress(ValueError):
        student.opened.remove(noted)


def _log_error(event: str, error: Exception) -> None:
    logger.warning(event, extra={"error_type": type(error).__name__})
