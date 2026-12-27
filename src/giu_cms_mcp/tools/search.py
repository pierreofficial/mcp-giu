"""`search` (P05 R1-R5, R9).

Searches the calling student's full-text index (T043): their announcements,
course items and notifications, and the text of the course files they may read
(the file access rule, D06). Hits are ranked best first and come 10 per page
(`HITS_PER_PAGE`), from `offset`; the footer gives the copy-ready call for the
next page (docs/engineering/design-system.md#chunking). Each hit says where it
is (course, week, `contentId`, page or slide, `notificationId`), shows a snippet
with the matches in bold, and gives the call that opens it.

The index holds only what has been read so far: course pages and notifications
read from the CMS, and files whose text was read. Every result says how much
that is. Group-chat messages are never indexed or searched.

With a `course`, it is first resolved like `get_course` (one all-courses
request, cached) and only that course's hits are kept, in any season. While some
of its files are not read yet (not downloaded, or still being read), the reply
says so and names them: its results are incomplete (P10 R8, T086).

With course loading on (T163), a search in a course also opens it. The files
closest to the question are read first and waited for, up to `WAIT_SECONDS`, and
the course page is read again before the answer is "no results", since a new file
may be on it. A search without a course never calls the CMS.
"""

import asyncio
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from mcp.server.mcpserver import Context

from giu_cms_mcp.loading import (
    PAGE_REREAD_SECONDS,
    CourseLoader,
    closest_files,
    items_by_url,
    loadable_links,
)
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.download import MAX_ATTEMPTS
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import (
    HIT_END,
    HIT_START,
    SearchCoverage,
    SearchHit,
    SearchResults,
)
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import ResolvedCourse, resolve_course
from giu_cms_mcp.tools.courses import (
    course_name,
    course_not_found,
    course_opened,
    peek_sync_page,
    read_course_page,
    sync_course,
)
from giu_cms_mcp.tools.output import (
    Argument,
    Markdown,
    chunk_footer,
    cms_tool_error,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import UserContext

MAX_QUERY_LENGTH = 500
WAIT_SECONDS = 8.0
"""How long a search in a course waits for the unread files closest to it."""
POLL_SECONDS = 0.3
_SHOWN_FILES = 10
_SHOWN_REASONS = 5
_SHOWN_CODES = 10
_KINDS = {
    "announcement": "Announcement",
    "item": "Course item",
    "notification": "Notification",
    "file": "File",
}
_MATCH = re.compile(f"{HIT_START}(.*?){HIT_END}", re.DOTALL)
# A line starting like this would be read as a heading, list, quote or rule.
_BLOCK_START = re.compile(r"^(?:[#>+=-]|\d+[.)])")


def register(server: GiuServer) -> None:
    """Add the search tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def search(
        ctx: Context[ServerState, Any],
        query: str,
        course: str | int | None = None,
        offset: int = 0,
        refresh: bool = False,
    ) -> str:
        """Search the student's CMS content: announcements, course items,
        notifications and the text of course files, best matches first.

        `query` is words to find, in any letter case; "quoted words" must
        appear together, `or` between words finds either, and -word leaves
        out hits with that word. Use a few key terms in the language of the
        text, usually English. Hits with all the words come first; when there
        are few, hits with other forms of the words or only some of them
        follow, and the reply says so. `course` (optional)
        keeps one course's hits, in any season: a course code ("CSEN 401"),
        part of its name or its courseId (if several courses match, the reply
        lists them: ask the student which one, then call again with its
        courseId).

        Each hit says where it is (course with courseId and seasonId, week,
        contentId, page or slide of a file, or notificationId), shows a short
        snippet with the matching words in bold, and gives the exact call
        that opens it, such as read_file with its pages; copy it as is.

        Only what has been read so far is searched: course pages opened with
        get_course or get_announcements, notifications listed or opened, and
        the files read so far. The reply says how much that covers. Give
        `course` whenever you know it: the server then reads the files closest
        to the question first and names the files not read yet. While it names
        any, never say that something isn't in the course. Group-chat messages
        are never searched.

        10 hits are shown, skipping the first `offset`. When more match, the
        last line gives the exact call for the next ones; copy it as is.
        """
        text = query_text(query)
        check_offset(offset)
        user = user_context(ctx, refresh=refresh)
        resolved = None if course is None else await resolve_course(user, course)
        course_id = None if resolved is None else resolved.course.course_id
        results = await user.search(text, course_id=course_id, offset=offset)
        if results is None:
            raise tool_error(
                "unsupported", "Search is not available: this server has no database."
            )
        files = NO_FILES
        state = ctx.request_context.lifespan_context
        if resolved is not None and state.file_reader is not None:
            course_search = _CourseSearch(
                user, state.file_reader, resolved, text, offset, results
            )
            if state.loader is None or await state.loader.paused():
                files = await course_search.files()
            else:
                course_opened(ctx, resolved, query=text)
                files = await course_search.load(state.loader)
            results = course_search.results
        return format_results(
            text, results, course=resolved, offset=offset, files=files
        )


@dataclass(frozen=True)
class CourseFiles:
    """What of a course's files a search can't find."""

    unread: Sequence[ContentItem] = ()
    """Not downloaded, or still being read."""
    pictures: Sequence[ContentItem] = ()
    """Read, except for the text in their pictures and scans (OCR)."""
    unreadable: Sequence[tuple[ContentItem, str]] = ()
    """Files that can't be read, each with the reason."""
    loading: bool = False
    """The server reads the unread ones by itself."""
    unchecked: bool = False
    """The course page couldn't be read again to look for new files."""


NO_FILES = CourseFiles()


class _CourseSearch:
    """A search in one course, repeated as the course's files are read."""

    def __init__(
        self,
        user: UserContext,
        reader: FileReader,
        resolved: ResolvedCourse,
        query: str,
        offset: int,
        results: SearchResults,
    ) -> None:
        self.results = results
        self._user = user
        self._reader = reader
        self._resolved = resolved
        self._query = query
        self._offset = offset
        self._page: CoursePage | None = None

    async def files(self) -> CourseFiles:
        """The state of the files on the course's page, if the page is known."""
        if self._page is None:
            cached = await peek_sync_page(
                self._user, sync_course(self._resolved.course, self._resolved.season)
            )
            if cached is None:
                return NO_FILES
            self._page = cached.value
        items = items_by_url(self._page)
        urls = [link.url for link in loadable_links(self._page)]
        stored = await self._reader.stored_files(urls)
        ocr_left = await self._reader.only_ocr_left(
            [file.id for file in stored.values() if file.status == "processing"]
        )
        unread: list[ContentItem] = []
        pictures: list[ContentItem] = []
        unreadable: list[tuple[ContentItem, str]] = []
        for url in urls:
            file = stored.get(url)
            if file is None:
                failure = self._reader.downloader.failure(url)
                if failure is not None and (
                    failure.permanent or failure.attempts >= MAX_ATTEMPTS
                ):
                    unreadable.append((items[url], failure.message))
                else:
                    unread.append(items[url])
            elif file.id in ocr_left:
                pictures.append(items[url])
            elif file.status in ("queued", "processing"):
                unread.append(items[url])
            elif file.status == "failed":
                unreadable.append((items[url], file.error or "It can't be read."))
        return CourseFiles(unread, pictures, unreadable)

    async def load(self, loader: CourseLoader) -> CourseFiles:
        """The same, after reading the page if needed and waiting for the unread
        files closest to the question."""
        unchecked = not await self._read_page()
        files = await self.files()
        if files.unread or files.pictures:
            await loader.wake(self._user.user_id)
            files = await self._wait(loader, files)
        return replace(files, loading=True, unchecked=unchecked)

    async def _read_page(self) -> bool:
        """Read the course page when the student has none, or when nothing was found
        on an old copy. False if it couldn't be read."""
        course, season = self._resolved.course, self._resolved.season
        cached = await peek_sync_page(self._user, sync_course(course, season))
        if cached is not None:
            self._page = cached.value
            old = (
                cached.age is not None
                and cached.age.total_seconds() > PAGE_REREAD_SECONDS
            )
            if self.results.total or not old:
                return True
        if self._user.cms_requests_available() <= 0:
            return False
        try:
            fresh = await read_course_page(self._user.refreshing(), course, season)
        except Exception as error:
            if cms_tool_error(error, course_not_found(course, season)) is None:
                raise
            return False
        self._page = fresh.value
        await self._search()
        return True

    async def _wait(self, loader: CourseLoader, files: CourseFiles) -> CourseFiles:
        """Wait for unread files, but not for OCR, which can take minutes, and not
        while a crowd shares the CMS requests."""
        assert self._page is not None
        closest = closest_files(self._page, self._query)
        await asyncio.to_thread(self._reader.downloader.raise_stored, closest)
        deadline = time.monotonic() + (0 if loader.crowded() else WAIT_SECONDS)
        read = len(files.unread)
        while True:
            unread = {item.file_url for item in files.unread}
            if len(unread) != read:
                read = len(unread)
                await self._search()
            found = self.results.total > self.results.looser
            waiting = unread.intersection(closest) if found or closest else unread
            if not waiting or time.monotonic() >= deadline:
                return files
            if not loader.running(self._user.user_id) and not await self._reading(
                waiting
            ):
                return files
            await asyncio.sleep(POLL_SECONDS)
            files = await self.files()

    async def _reading(self, urls: set[str | None]) -> bool:
        """Whether one of the files is stored: the worker is reading it."""
        return bool(await self._reader.stored_files([url for url in urls if url]))

    async def _search(self) -> None:
        results = await self._user.search(
            self._query,
            course_id=self._resolved.course.course_id,
            offset=self._offset,
        )
        if results is not None:
            self.results = results


def query_text(value: str) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text:
        raise tool_error(
            "not_found", 'query must be words to search for, such as "lab 5 deadline".'
        )
    if len(text) > MAX_QUERY_LENGTH:
        raise tool_error(
            "not_found",
            f"query is too long: use at most {MAX_QUERY_LENGTH} characters, a few "
            "words that the text you want would contain.",
        )
    return text


def check_offset(offset: int) -> None:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise tool_error(
            "not_found", "offset must be a whole number of hits to skip, 0 or more."
        )


def format_results(
    query: str,
    results: SearchResults,
    *,
    course: ResolvedCourse | None = None,
    offset: int = 0,
    files: CourseFiles = NO_FILES,
) -> str:
    """One page of `results` with the coverage line and footer; see `search`.
    `files` is what of `course`'s files can't be found yet."""
    title = heading(Markdown(f"Search results for {code(query)}"))
    filters = ""
    if course is not None:
        found = course.course
        filters = (
            f"_Only course {course_name(found)} "
            f"({inline_id('courseId', found.course_id)}), any season._"
        )
    coverage = _coverage(results.coverage, course)
    notice = _files_notice(course, files)
    total = results.total
    if total == 0:
        return compose(title, filters, coverage, notice, _no_hits(course, files))
    if not results.hits:
        raise tool_error(
            "not_found",
            f"offset {offset} is past the end: {_count(total, 'hit')} match. Call "
            f"{code(tool_call('search', **_arguments(query, course, 0)))} to start "
            "from the best.",
        )
    last = offset + len(results.hits)
    next_call = None
    if last < total:
        next_call = tool_call("search", **_arguments(query, course, last))
    footer = chunk_footer(
        unit="hits",
        first=offset + 1,
        last=last,
        total=total,
        next_call=next_call,
        end="End of results.",
    )
    hits = [_hit(offset + n, hit) for n, hit in enumerate(results.hits, start=1)]
    looser = _looser_note(total - results.looser, results.looser)
    return compose(title, filters, coverage, notice, looser, *hits, footer=footer)


def _looser_note(exact: int, looser: int) -> str:
    """Which hits don't have all the words, so the AI checks them before using them."""
    if not looser:
        return ""
    others = "other forms of them or only some of them, best first"
    if not exact:
        return f"_No text has all of these words. The hits have {others}._"
    first = "Only the first hit has" if exact == 1 else f"The first {exact} hits have"
    return f"_{first} all of these words. The others have {others}._"


def _hit(number: int, hit: SearchHit) -> str:
    lines: list[str] = [heading(f"{number}. {hit.title}", level=3), _where(hit)]
    snippet = snippet_markdown(hit.snippet)
    if snippet:
        lines.append(f"> {snippet}")
    lines.append(f"Open: {code(_open_call(hit))}")
    return compose(*lines)


def _where(hit: SearchHit) -> Markdown:
    """The hit's kind and location, on one line."""
    parts: list[str] = []
    if hit.kind == "file" and hit.page is not None:
        unit = "Slide" if hit.slides else "Page"
        name = code(hit.file_name) if hit.file_name else "a file"
        parts.append(f"{unit} {hit.page} of {name}")
        if hit.inner_path is not None:
            parts.append(inline_id("inner_path", hit.inner_path))
    else:
        parts.append(_KINDS[hit.kind])
    if hit.course_id is not None:
        parts.append(_course(hit, hit.course_id))
    if hit.week is not None:
        parts.append(f"Week {escape_markdown(hit.week)}")
    if hit.posted_at is not None:
        parts.append(f"Posted {escape_markdown(hit.posted_at[:10])}")
    if hit.content_id is not None:
        parts.append(inline_id("contentId", hit.content_id))
    if hit.notification_id is not None:
        parts.append(inline_id("notificationId", hit.notification_id))
    return Markdown(" \N{MIDDLE DOT} ".join(parts))


def _course(hit: SearchHit, course_id: int) -> str:
    name = " \N{EN DASH} ".join(
        p for p in (hit.course_code, hit.course_name) if p and p.strip()
    )
    ids = [inline_id("courseId", course_id)]
    if hit.season_id is not None:
        ids.append(inline_id("seasonId", hit.season_id))
    where = ", ".join(ids)
    return f"{escape_markdown(name)} ({where})" if name else where


def _open_call(hit: SearchHit) -> str:
    """The copy-ready call that shows the hit."""
    if hit.kind == "notification" and hit.notification_id is not None:
        return tool_call("get_notification", id=hit.notification_id)
    if hit.course_id is None:
        return tool_call("get_notifications")
    where: dict[str, Argument] = {"course": hit.course_id}
    if hit.season_id is not None:
        where["season"] = hit.season_id
    if hit.has_file and hit.content_id is not None:
        arguments: dict[str, Argument] = {**where, "contentId": hit.content_id}
        if hit.inner_path is not None:
            arguments["inner_path"] = hit.inner_path
        if hit.page is not None:
            arguments["slides" if hit.slides else "pages"] = hit.page
        return tool_call("read_file", **arguments)
    if hit.kind == "announcement" and hit.week is None:
        return tool_call("get_announcements", **where)
    return tool_call("get_course", **where)


def snippet_markdown(snippet: str) -> Markdown:
    """A `SearchHit.snippet` as one line of Markdown: the text escaped, each
    match in bold."""
    text = " ".join(snippet.split())
    # Neighboring matches ("lab 5") are bolded as one.
    text = re.sub(f"{HIT_END}( ){HIT_START}", r"\1", text)
    parts: list[str] = []
    end = 0
    for match in _MATCH.finditer(text):
        parts.append(_plain(text[end : match.start()]))
        found = escape_markdown(match.group(1))
        parts.append(f"**{found}**" if found else "")
        end = match.end()
    parts.append(_plain(text[end:]))
    line = "".join(parts).strip()
    return Markdown(_BLOCK_START.sub(lambda m: _escape_start(m.group()), line))


def _plain(text: str) -> str:
    """`text` escaped, keeping a space at either end (it separates a match)."""
    text = text.replace(HIT_START, "").replace(HIT_END, "")
    lead = " " if text.startswith(" ") else ""
    trail = " " if text.endswith(" ") and text.strip() else ""
    return f"{lead}{escape_markdown(text)}{trail}"


def _escape_start(start: str) -> str:
    return f"{start[:-1]}\\{start[-1]}"


def _coverage(coverage: SearchCoverage, course: ResolvedCourse | None) -> str:
    """What the search covered: P05 R5."""
    if not (coverage.course_pages or coverage.notifications or coverage.files):
        where = "for this course " if course is not None else ""
        return (
            f"_Nothing has been read {where}yet, so there is nothing to search: "
            f"search covers only course pages opened with {code('get_course')}, "
            f"notifications listed with {code('get_notifications')} and files read "
            f"with {code('read_file')}._"
        )
    pages = _count(coverage.course_pages, "course page")
    codes = coverage.course_codes
    if codes:
        shown = ", ".join(escape_markdown(c) for c in codes[:_SHOWN_CODES])
        more = len(codes) - _SHOWN_CODES
        pages += f" ({shown}{f' and {more} more' if more > 0 else ''})"
    covered = (
        f"{pages}, {_count(coverage.notifications, 'notification')} and the text of "
        f"{_count(coverage.files, 'file')}"
    )
    return (
        f"_Searched what has been read so far: {covered}. Other courses, seasons "
        "and files are not searched until they are opened._"
    )


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _files_notice(course: ResolvedCourse | None, files: CourseFiles) -> str:
    """P10 R8: the course's files not read yet, by name, so its results are
    incomplete, and the files that can't be read."""
    if course is None:
        return ""
    lines: list[str] = []
    if files.unread:
        one = len(files.unread) == 1
        count = "1 file" if one else f"{len(files.unread)} files"
        them = "it" if one else "them"
        lines.append(
            f"**Incomplete results:** {count} in this course {'is' if one else 'are'} "
            f"not read yet: {_file_names(files.unread)}."
        )
        if files.loading:
            lines.append(
                f"The server is reading {them} now: search again in a few seconds, or "
                f"open the one you need with {code('read_file')}."
            )
        else:
            sync = tool_call(
                "sync",
                course=course.course.course_id,
                season=course.season.season_id,
                include_files=True,
            )
            lines.append(f"Read {them} with {code('read_file')} or run {code(sync)}.")
    if files.pictures:
        lines.append(
            f"**Incomplete results:** the text in pictures and scans of "
            f"{_count(len(files.pictures), 'file')} is still being read: "
            f"{_file_names(files.pictures)}."
        )
    if files.unreadable:
        shown = "; ".join(
            f"{_file_name(item)}: {escape_markdown(reason)}"
            for item, reason in files.unreadable[:_SHOWN_REASONS]
        )
        more = len(files.unreadable) - _SHOWN_REASONS
        lines.append(
            f"Can't be read, so not searched: {shown}"
            f"{f'; and {more} more' if more > 0 else ''}"
        )
    if files.unchecked:
        lines.append(
            "The course page couldn't be read just now, so a file added recently may "
            "be missing."
        )
    return " ".join(lines)


def _file_names(items: Sequence[ContentItem]) -> str:
    names = ", ".join(_file_name(item) for item in items[:_SHOWN_FILES])
    more = len(items) - _SHOWN_FILES
    return f"{names}{f' and {more} more' if more > 0 else ''}"


def _file_name(item: ContentItem) -> str:
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    return f"{title} ({inline_id('contentId', item.content_id)})"


def _no_hits(course: ResolvedCourse | None, files: CourseFiles) -> str:
    if course is None:
        return (
            "No results in what has been read so far. Try other words, such as a "
            f"synonym or the English term, or give {code('course')}: the server then "
            "reads that course's files too."
        )
    if files.unread or files.pictures or files.unchecked:
        return (
            "No results in this course among what has been read. That doesn't mean it "
            "isn't there: search again once the files above are read, or try other "
            "words, such as a synonym or the English term."
        )
    return (
        "No results in this course. Try other words, such as a synonym or the English "
        "term, or open the course or file it may be in first."
    )


def _arguments(
    query: str, course: ResolvedCourse | None, offset: int
) -> dict[str, Argument]:
    arguments: dict[str, Argument] = {"query": query}
    if course is not None:
        arguments["course"] = course.course.course_id
    if offset:
        arguments["offset"] = offset
    return arguments
