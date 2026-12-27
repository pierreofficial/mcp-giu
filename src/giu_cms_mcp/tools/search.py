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
request, cached) and only that course's hits are kept, in any season. The
search itself never calls the CMS; `refresh: true` only reads the course list
again. If that course's page is cached and some of its files are not read yet
(not downloaded, or still being read), the reply says so: its results may be
incomplete (P10 R8, T086).
"""

import re
from typing import Any

from mcp.server.mcpserver import Context

from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.download import is_video
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import (
    HIT_END,
    HIT_START,
    SearchCoverage,
    SearchHit,
    SearchResults,
)
from giu_cms_mcp.tools.annotations import READ_ONLY_LOCAL
from giu_cms_mcp.tools.course_arg import ResolvedCourse, resolve_course
from giu_cms_mcp.tools.courses import cached_course_page, course_name
from giu_cms_mcp.tools.output import (
    Argument,
    Markdown,
    chunk_footer,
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

    @server.tool(annotations=READ_ONLY_LOCAL)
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
        files whose text was read with read_file. The reply says how much
        that covers; open a course or file first to search it. With a
        `course`, it also says how many of its files are not read yet, so its
        results may be incomplete. Group-chat messages are never searched.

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
        unread = 0
        reader = ctx.request_context.lifespan_context.file_reader
        if resolved is not None and reader is not None:
            unread = await unread_files(reader, user, resolved)
        return format_results(
            text, results, course=resolved, offset=offset, unread=unread
        )


async def unread_files(
    reader: FileReader, user: UserContext, course: ResolvedCourse
) -> int:
    """How many file items on `course`'s cached page are not read yet: not
    downloaded, or still being read. 0 if the page isn't cached (search never
    reads the CMS)."""
    page = await cached_course_page(user, course.course, course.season)
    if page is None:
        return 0
    urls = [
        item.file_url
        for week in page.weeks
        for item in week.items
        if item.file_url is not None and not is_video(item)
    ]
    stored = await reader.stored_files(urls)
    return sum(
        1
        for url in urls
        if url not in stored or stored[url].status in ("queued", "processing")
    )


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
    unread: int = 0,
) -> str:
    """One page of `results` with the coverage line and footer; see `search`.
    `unread` is how many of `course`'s files are not read yet."""
    title = heading(Markdown(f"Search results for {code(query)}"))
    filters = ""
    if course is not None:
        found = course.course
        filters = (
            f"_Only course {course_name(found)} "
            f"({inline_id('courseId', found.course_id)}), any season._"
        )
    coverage = _coverage(results.coverage, course)
    notice = _unread_notice(course, unread)
    total = results.total
    if total == 0:
        return compose(title, filters, coverage, notice, _no_hits(course, unread))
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


def _unread_notice(course: ResolvedCourse | None, unread: int) -> str:
    """P10 R8: the course's files not read yet, so its results may be incomplete."""
    if course is None or not unread:
        return ""
    sync = tool_call(
        "sync",
        course=course.course.course_id,
        season=course.season.season_id,
        include_files=True,
    )
    files = (
        "1 file in this course is"
        if unread == 1
        else f"{unread} files in this course are"
    )
    them = "it" if unread == 1 else "them"
    return (
        f"_{files} not read yet; results may be incomplete. Read {them} with "
        f"{code('read_file')} or run {code(sync)}._"
    )


def _no_hits(course: ResolvedCourse | None, unread: int = 0) -> str:
    where = " in this course" if course is not None else ""
    if course is not None and unread:
        return (
            f"No results{where} among what has been read. Read the files not read "
            "yet (above), then search again, or try other words, such as a synonym "
            "or the English term."
        )
    return (
        f"No results{where}. Try other words, such as a synonym or the English "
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
