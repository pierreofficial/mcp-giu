"""Course tools: `list_courses` (P02 R1, R2).

`season="current"` (the default) reads the home page, `"all"` or a season ID
the all-courses page. The per-user cache comes with T041.
"""

from typing import Any

from mcp.server.mcpserver import Context

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH, Season, parse_all_courses
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.home import HOME_PATH, parse_current_courses
from giu_cms_mcp.server import GiuServer, ServerState, user_context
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

_ALL_COURSES_NOT_FOUND = "The CMS page with all your courses was not found."
_SEE_SEASONS = Markdown(
    f"Call {code(tool_call('list_courses', season='all'))} to see every season "
    "with its seasonId."
)


def register(server: GiuServer) -> None:
    """Add the course tools to `server`."""

    @server.tool()
    async def list_courses(
        ctx: Context[ServerState, Any], season: str | int = "current"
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
        or asks what they're taking.
        """
        wanted = _season(season)
        user = user_context(ctx)
        if wanted == "current":
            with cms_errors("The CMS home page with the course list was not found."):
                response = await user.cms_get(HOME_PATH)
                response.raise_for_status()
                courses = parse_current_courses(response.text)
            return format_courses(courses)

        with cms_errors(_ALL_COURSES_NOT_FOUND):
            response = await user.cms_get(ALL_COURSES_PATH)
            response.raise_for_status()
            seasons = parse_all_courses(response.text)
        if wanted == "all":
            return format_all_seasons(seasons)
        for found in seasons:
            if found.season_id == wanted:
                return format_season(found)
        raise tool_error(
            "not_found",
            f"You have no courses in season {wanted}. {_SEE_SEASONS}",
        )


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


def format_courses(courses: list[Course]) -> str:
    """The course list as Markdown: a heading, then a table, or a short note if empty."""
    if not courses:
        return compose(heading("Current courses"), "No courses in the current season.")
    seasons = ", ".join(str(s) for s in dict.fromkeys(c.season_id for c in courses))
    return compose(
        heading(f"Current courses (seasonId: {seasons})"), _course_table(courses)
    )


def format_all_seasons(seasons: list[Season]) -> str:
    """Every season, newest (highest seasonId) first, each with its course table."""
    if not seasons:
        return compose(heading("All courses"), "No courses in any season.")
    count = sum(len(season.courses) for season in seasons)
    blocks: list[str] = [
        heading(
            f"All courses ({_plural(len(seasons), 'season')}, "
            f"{_plural(count, 'course')})"
        )
    ]
    for season in sorted(seasons, key=lambda s: s.season_id, reverse=True):
        blocks += [heading(_season_title(season), level=3), _season_body(season)]
    return compose(*blocks)


def format_season(season: Season) -> str:
    """One season's courses: a heading with its title, then its table."""
    return compose(
        heading(Markdown(f"Courses in {_season_title(season)}")), _season_body(season)
    )


def _season_title(season: Season) -> Markdown:
    """`Winter 2026 (`seasonId: 70`, current)`, escaped."""
    details = inline_id("seasonId", season.season_id)
    if season.current:
        details = Markdown(f"{details}, current")
    if not season.title:
        return Markdown(f"season ({details})")
    return Markdown(f"{escape_markdown(season.title)} ({details})")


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
