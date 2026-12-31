"""Course tools: `list_courses` (P02 R1, R2) and `get_course` (P02 R3, R4).

`list_courses` reads the all-courses page, the page (and cache entry) the other
course tools start with. For `season="current"` (the default) it also reads the
home page, but only when no season is marked current (T159).

`get_course` resolves its `course` argument (T019), then reads that course's
page in the resolved season, current or previous, and returns its
announcements, then its weeks and items. Videos are given as links only and
never downloaded.

Both read through the per-user cache (T041): the course lists for 24 hours, a
current-season course page for 30 minutes and a previous season's for 7 days. A
result served from the cache ends with how old it is; `refresh: true` reads the
CMS again.

Every course page read from the CMS records its file links for the caller (the
file access rule, T042), so `read_file` and `view_page` can read those files, and
adds its announcements and items to the caller's full-text index (T043).

A course page read from the CMS (not from the cache) also records the caller's
announcements version for change tracking (T045, D10): any tool that loads the
page counts as the student's fetch.
"""

import logging
import re
import time
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.all_courses import Season
from giu_cms_mcp.parsers.announcements import (
    announcements_markdown,
    history_markdown,
    link_url,
)
from giu_cms_mcp.parsers.course_page import (
    PAGE,
    ContentItem,
    CoursePage,
    Week,
    course_page_path,
    parse_course_page,
)
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.home import HOME_PATH, parse_current_courses
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.access import file_links
from giu_cms_mcp.store.cache import (
    COURSE_LIST_TTL,
    COURSE_PAGE_TTL,
    COURSES_CURRENT_KEY,
    PAST_COURSE_PAGE_TTL,
    course_page_key,
)
from giu_cms_mcp.store.sync import SyncCourse
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import (
    SEE_COURSES,
    ResolvedCourse,
    read_all_courses,
    resolve_course,
    season_title,
)
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

logger = logging.getLogger(__name__)

_COURSES = TypeAdapter(list[Course])
_COURSE_PAGE = TypeAdapter(CoursePage)

_START_TAG = re.compile(r"<[A-Za-z]")

_SEE_SEASONS = Markdown(
    f"Call {code(tool_call('list_courses', season='all'))} to see every season "
    "with its seasonId."
)


def register(server: GiuServer) -> None:
    """Add the course tools to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def list_courses(
        ctx: Context[ServerState, Any],
        season: str | int = "current",
        refresh: bool = False,
    ) -> str:
        """List the student's courses, by default in the current season.

        `season` is "current" (default), "all" for every season including
        previous ones, or a seasonId such as 70 for that season only.
        Returns Markdown tables with each course's code, name, courseId,
        seasonId and whether it is active (a dropped course shows as not
        active; it says nothing about the season). With "all", seasons come
        newest first, each with its title, and the current one is marked.
        Use the courseId and seasonId to open a course, including one from a
        previous season. Call this first when the student mentions a course
        or asks what they're taking. The lists are cached for 24 hours; a
        cached result says how old it is, and refresh: true reads the CMS again.
        """
        wanted = _season(season)
        user = user_context(ctx, refresh=refresh)
        if wanted == "current":
            courses = await read_current_courses(user)
            return format_courses(courses.value, cached_age=courses.age)

        seasons = await read_all_courses(user)
        if wanted == "all":
            return format_all_seasons(seasons.value, cached_age=seasons.age)
        found = _find_season(seasons.value, wanted)
        if found is None and seasons.age is not None:
            seasons = await read_all_courses(user.refreshing())
            found = _find_season(seasons.value, wanted)
        if found is not None:
            return format_season(found, cached_age=seasons.age)
        raise tool_error(
            "not_found",
            f"You have no courses in season {wanted}. {_SEE_SEASONS}",
        )

    @server.tool(annotations=READ_ONLY)
    async def get_course(
        ctx: Context[ServerState, Any],
        course: str | int,
        season: str | int | None = None,
        refresh: bool = False,
    ) -> str:
        """Open one course: its announcements, then its weeks and their items.

        `course` is a course code ("CSEN 401"), part of its name
        ("programming") or its courseId (2617). `season` is a seasonId such
        as 70 or "current"; leave it out to use the latest season with that
        course, including a previous one (the reply says which). If several
        courses match, the reply lists them: ask the student which one, then
        call again with its courseId and seasonId from that list or from
        list_courses.

        Returns the course announcements as Markdown first, then each week in
        the CMS's order, headed by its start date, with its announcement,
        description and items. Each item has its number, title, type, file
        name and type, description, links and contentId, the ID that names
        the item in later calls. A video item gives its link only; videos are
        never downloaded or transcribed. A page is cached for 30 minutes (7
        days for a previous season); a cached result says how old it is, and
        refresh: true reads the CMS again.
        """
        user = user_context(ctx, refresh=refresh)
        resolved = await resolve_course(user, course, season)
        course_opened(ctx, resolved)
        with cms_errors(course_not_found(resolved.course, resolved.season)):
            page = await read_course_page(user, resolved.course, resolved.season)
        return format_course(resolved, page.value, cached_age=page.age)


async def read_current_courses(user: UserContext) -> Cached[list[Course]]:
    """The courses of the season the all-courses page marks as current, or the home
    page's course list when it marks none. Cached per user for `COURSE_LIST_TTL`.

    Raises `ToolError` for CMS errors (`cms_errors`).
    """
    seasons = await read_all_courses(user)
    current = next((s for s in seasons.value if s.current), None)
    if current is not None:
        return Cached(list(current.courses), seasons.age)

    async def read() -> list[Course]:
        with cms_errors("The CMS home page with the course list was not found."):
            response = await user.cms_get(HOME_PATH)
            response.raise_for_status()
            return parse_current_courses(response.text)

    return await user.cached(COURSES_CURRENT_KEY, COURSE_LIST_TTL, _COURSES, read)


async def read_course_page(
    user: UserContext, course: Course, season: Season
) -> Cached[CoursePage]:
    """Read and parse `course`'s page in `season`, cached per user for
    `COURSE_PAGE_TTL`, or `PAST_COURSE_PAGE_TTL` for a previous season.

    A page read from the CMS (not the cache) records its file links for the user
    (`UserContext.record_file_access`, T042) and their announcements version
    (`UserContext.record_announcements`, T045), and is indexed for them
    (`UserContext.index_course_page`, T043).

    Raises what `cms_errors` maps: CMS errors, and `LayoutChanged` also when
    the CMS answers with another course or season than the one asked for.
    Errors are never cached.
    """

    async def read() -> CoursePage:
        response = await user.cms_get(
            course_page_path(course.course_id, season.season_id)
        )
        response.raise_for_status()
        page = _parse_course_page(response.text)
        if (page.course_id, page.season_id) != (course.course_id, season.season_id):
            raise LayoutChanged(PAGE)
        await user.record_file_access(file_links(page))
        await user.record_announcements(
            page.course_id, page.season_id, history_markdown(page.announcements_html)
        )
        await user.index_course_page(page)
        return page

    ttl = COURSE_PAGE_TTL if season.current else PAST_COURSE_PAGE_TTL
    key = course_page_key(course.course_id, season.season_id)
    return await user.cached(key, ttl, _COURSE_PAGE, read)


def _parse_course_page(html: str) -> CoursePage:
    """`parse_course_page`, logging how long it took and how big the page is.

    Numbers only: nothing about the course, the page's content or the user.
    """
    started = time.monotonic()
    try:
        return parse_course_page(html)
    finally:
        logger.info(
            "course_page_parsed",
            extra={
                "duration_ms": round((time.monotonic() - started) * 1000),
                "chars": len(html),
                "tags": len(_START_TAG.findall(html)),
            },
        )


def _course_and_season(course: SyncCourse) -> tuple[Course, Season]:
    """`course` as `read_course_page` takes it."""
    return (
        Course(
            code=course.code,
            name=course.name,
            course_id=course.course_id,
            season_id=course.season_id,
            status="Active",
        ),
        Season(
            season_id=course.season_id, title="", current=course.current, courses=()
        ),
    )


def sync_course(course: Course, season: Season) -> SyncCourse:
    """`course` as `sync` and the course loader keep it."""
    return SyncCourse(
        course_id=course.course_id,
        season_id=season.season_id,
        code=course.code,
        name=course.name,
        current=season.current,
    )


async def read_sync_page(user: UserContext, course: SyncCourse) -> CoursePage:
    """`read_course_page` for a `SyncCourse`."""
    return (await read_course_page(user, *_course_and_season(course))).value


async def peek_sync_page(
    user: UserContext, course: SyncCourse
) -> Cached[CoursePage] | None:
    """The page in the user's cache, if it is there: never reads the CMS."""
    return await user.peek_cached(
        course_page_key(course.course_id, course.season_id), _COURSE_PAGE
    )


def course_opened(
    ctx: Context[ServerState, Any],
    resolved: ResolvedCourse,
    *,
    query: str = "",
    content_id: int | None = None,
) -> None:
    """The student opened this course: its files are loaded after the reply (T163)."""
    state = ctx.request_context.lifespan_context
    if state.loader is not None:
        state.loader.opened(
            state.resolve_user_id(ctx),
            sync_course(resolved.course, resolved.season),
            query=query,
            content_id=content_id,
        )


def course_not_found(course: Course, season: Season) -> str:
    """The `not_found` sentence for `course`'s page in `season`."""
    return (
        f"The CMS page of {course_name(course)} in "
        f"{season_title(season)} was not found. {SEE_COURSES}"
    )


def _find_season(seasons: list[Season], season_id: int | str) -> Season | None:
    return next((s for s in seasons if s.season_id == season_id), None)


def _season(value: str | int) -> int | str:
    """`"current"`, `"all"` or a season ID, from the `season` argument."""
    if isinstance(value, str):
        word = value.strip().casefold()
        if word in ("current", "all"):
            return word
        if word.isascii() and word.isdigit():
            value = int(word)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    raise tool_error(
        "not_found",
        'season must be "current", "all" or a seasonId (a number such as 70). '
        f"{_SEE_SEASONS}",
    )


def format_courses(
    courses: list[Course], *, cached_age: timedelta | None = None
) -> str:
    """The course list as Markdown: a heading, then a table, or a short note if empty."""
    if not courses:
        return compose(
            heading("Current courses"),
            "No courses in the current season.",
            cached_age=cached_age,
        )
    seasons = ", ".join(str(s) for s in dict.fromkeys(c.season_id for c in courses))
    return compose(
        heading(f"Current courses (seasonId: {seasons})"),
        _course_table(courses),
        cached_age=cached_age,
    )


def format_all_seasons(
    seasons: list[Season], *, cached_age: timedelta | None = None
) -> str:
    """Every season, newest (highest seasonId) first, each with its course table."""
    if not seasons:
        return compose(
            heading("All courses"), "No courses in any season.", cached_age=cached_age
        )
    count = sum(len(season.courses) for season in seasons)
    blocks: list[str] = [
        heading(
            f"All courses ({_plural(len(seasons), 'season')}, "
            f"{_plural(count, 'course')})"
        )
    ]
    for season in sorted(seasons, key=lambda s: s.season_id, reverse=True):
        blocks += [heading(season_title(season), level=3), _season_body(season)]
    return compose(*blocks, cached_age=cached_age)


def format_season(season: Season, *, cached_age: timedelta | None = None) -> str:
    """One season's courses: a heading with its title, then its table."""
    return compose(
        heading(Markdown(f"Courses in {season_title(season)}")),
        _season_body(season),
        cached_age=cached_age,
    )


def _season_body(season: Season) -> str:
    if not season.courses:
        return "No courses in this season."
    return _course_table(list(season.courses))


def _course_table(courses: list[Course]) -> Markdown:
    rows = [
        (
            course.code,
            course.name,
            course.course_id,
            course.season_id,
            "yes" if course.active else f"no ({course.status})",
        )
        for course in courses
    ]
    return table(["Code", "Name", "courseId", "seasonId", "Active"], rows)


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


# get_course ------------------------------------------------------------------

# Text that would start a heading, quote or list at the start of a list item's line.
_LINE_START = re.compile(r"^(?:[#>+-]|[0-9]{1,9}(?=[.)]))")


def format_course(
    resolved: ResolvedCourse,
    page: CoursePage,
    *,
    cached_age: timedelta | None = None,
) -> str:
    """A course page as Markdown: heading, season note, announcements, then each week."""
    weeks = [_week(week) for week in page.weeks] or ["_No weeks._"]
    return compose(
        heading(
            Markdown(
                f"{course_name(resolved.course)} "
                f"({inline_id('courseId', resolved.course.course_id)}) in "
                f"{season_title(resolved.season)}"
            )
        ),
        resolved.note or "",
        heading("Announcements", level=3),
        announcements_markdown(page.announcements_html, min_level=4),
        *weeks,
        cached_age=cached_age,
    )


def course_name(course: Course) -> Markdown:
    """`CSEN 401 – Example Programming Lab`, escaped."""
    parts = [part for part in (course.code, course.name) if part.strip()]
    return escape_markdown(" \N{EN DASH} ".join(parts) or "Course")


def _week(week: Week) -> str:
    blocks: list[str] = [heading(f"Week {week.start.isoformat()}", level=3)]
    if week.announcement.strip():
        blocks.append(f"**Announcement:** {escape_markdown(week.announcement)}")
    if week.description.strip():
        blocks.append(f"**Description:** {escape_markdown(week.description)}")
    items = [_item(item) for item in week.items]
    blocks.append("\n".join(items) if items else "_No items._")
    return compose(*blocks)


def _item(item: ContentItem) -> str:
    """One item line, then its description, video and links as nested lines."""
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    details: list[str] = []
    if item.type.strip():
        details.append(escape_markdown(item.type))
    if item.file_name is not None:
        name = code(item.file_name)
        details.append(
            f"{escape_markdown(item.file_type.upper())} {name}"
            if item.file_type
            else name
        )
    shown = f" ({', '.join(details)})" if details else ""
    lines = [
        f"- **{title}**{shown} \N{EM DASH} {inline_id('contentId', item.content_id)}"
    ]

    if item.description.strip():
        lines.append(f"  - {_line_start_safe(escape_markdown(item.description))}")
    video = link_url(item.video_url) if item.video_url is not None else None
    if video is not None:
        lines.append(f"  - Video (link only): <{video}>")
    links = [url for url in map(link_url, item.links) if url is not None]
    lines.extend(f"  - Link: <{url}>" for url in links)
    return "\n".join(lines)


def _line_start_safe(text: Markdown) -> Markdown:
    """`text`, escaped so its start isn't read as a heading, quote or list marker."""
    match = _LINE_START.match(text)
    if match is None:
        return text
    if match.group().isdigit():
        end = match.end()
        return Markdown(f"{text[:end]}\\{text[end:]}")
    return Markdown(f"\\{text}")
