"""`get_announcements` (P03 R1, R2): course announcements, as-is, as Markdown.

With no `course`, it reads the all-courses page once, then each course page
of the current season (or of `season`) one after another, so one call costs
one request per course plus one, within the per-user rate limit. Dropped
courses are left out, since the CMS doesn't open their pages. A course whose
page can't be read gets its error under its heading and the others are still
returned; only a rejected password, or every course failing, fails the call.

With a `course`, it resolves it like `get_course` and reads that page only.
Change tracking comes with T045 and the per-user cache with T041.
"""

from typing import Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH, Season, parse_all_courses
from giu_cms_mcp.parsers.announcements import announcements_markdown
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.course_arg import (
    ALL_COURSES_NOT_FOUND,
    SEE_COURSES,
    ResolvedCourse,
    resolve_course,
    season_title,
)
from giu_cms_mcp.tools.courses import course_name, course_not_found, read_course_page
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    cms_tool_error,
    compose,
    heading,
    inline_id,
    tool_error,
)
from giu_cms_mcp.user_context import UserContext


def register(server: GiuServer) -> None:
    """Add the announcements tool to `server`."""

    @server.tool()
    async def get_announcements(
        ctx: Context[ServerState, Any],
        course: str | int | None = None,
        season: str | int | None = None,
    ) -> str:
        """Read the announcements section of every current course, or of one course.

        Leave `course` out to get every course of the current season in one
        call, each under its own heading with its courseId; dropped courses
        are left out. With `course` left out, `season` is "current" (default)
        or a seasonId such as 70 for every course of that season.

        `course` is a course code ("CSEN 401"), part of its name
        ("programming") or its courseId (2617); then only that course is
        read. With a course, `season` is a seasonId or "current"; leave it out
        to use the latest season with that course. If several courses match,
        the reply lists them: ask the student which one, then call again with
        its courseId and seasonId.

        Each section is the course's announcements block as staff wrote it,
        converted to Markdown as-is (headings, lists, links and tables kept),
        or "No announcements." when it is empty. Read it for quiz dates,
        deadlines, office hours and links. If one course's page can't be
        read, its section holds the error and the other courses are still
        shown.
        """
        user = user_context(ctx)
        if course is None:
            wanted = _season(season)
            with cms_errors(ALL_COURSES_NOT_FOUND):
                response = await user.cms_get(ALL_COURSES_PATH)
                response.raise_for_status()
                seasons = parse_all_courses(response.text)
            return await _all_announcements(user, _pick(seasons, wanted))

        resolved = await resolve_course(user, course, season)
        with cms_errors(course_not_found(resolved.course, resolved.season)):
            page = await read_course_page(user, resolved.course, resolved.season)
        return format_course_announcements(
            resolved, announcements_markdown(page.announcements_html, min_level=3)
        )


def _season(value: str | int | None) -> int | Literal["current"]:
    """`"current"` or a seasonId, from `season` when no course is given."""
    if value is None:
        return "current"
    if isinstance(value, str):
        word = value.strip().casefold()
        if word == "current":
            return "current"
        if word.isascii() and word.isdigit():
            value = int(word)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    raise tool_error(
        "not_found",
        f'season must be "current" or a seasonId (a number such as 70). {SEE_COURSES}',
    )


def _pick(seasons: list[Season], wanted: int | Literal["current"]) -> Season:
    if wanted == "current":
        current = [s for s in seasons if s.current]
        if not current:
            raise tool_error(
                "not_found",
                "The CMS doesn't mark any of your seasons as current. Give a "
                f"seasonId as season. {SEE_COURSES}",
            )
        return max(current, key=lambda s: s.season_id)
    for found in seasons:
        if found.season_id == wanted:
            return found
    raise tool_error(
        "not_found", f"You have no courses in season {wanted}. {SEE_COURSES}"
    )


async def _all_announcements(user: UserContext, season: Season) -> str:
    """Each active course's section in `season`, read one course page at a time."""
    sections: list[tuple[Course, Markdown]] = []
    errors: list[ToolError] = []
    for found in (c for c in season.courses if c.active):
        try:
            page = await read_course_page(user, found, season)
        except Exception as error:
            converted = cms_tool_error(error, course_not_found(found, season))
            if converted is None:
                raise
            if isinstance(error, CmsAuthError):
                # The password was rejected and won't be sent again: stop here.
                raise converted from None
            errors.append(converted)
            sections.append((found, Markdown(str(converted))))
        else:
            body = announcements_markdown(page.announcements_html, min_level=4)
            sections.append((found, body))
    if errors and len(errors) == len(sections):
        # Nothing could be read: fail the call, like a single course would.
        raise errors[0]
    return format_all_announcements(season, sections)


def format_all_announcements(
    season: Season, sections: list[tuple[Course, Markdown]]
) -> str:
    """A heading for the season, then each course's heading and its section."""
    blocks: list[str] = [heading(Markdown(f"Announcements in {season_title(season)}"))]
    if not sections:
        blocks.append("No active courses in this season.")
    for found, body in sections:
        blocks += [heading(_course_heading(found), level=3), body]
    return compose(*blocks)


def format_course_announcements(resolved: ResolvedCourse, body: Markdown) -> str:
    """One course's section: its heading with the season, the season note, then the section."""
    title = Markdown(
        f"Announcements: {_course_heading(resolved.course)} in "
        f"{season_title(resolved.season)}"
    )
    return compose(heading(title), resolved.note or "", body)


def _course_heading(course: Course) -> Markdown:
    return Markdown(
        f"{course_name(course)} ({inline_id('courseId', course.course_id)})"
    )
