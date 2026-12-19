"""Course tools: `list_courses` (P02 R1).

Only the current season for now; previous seasons (`season="all"` or a season
ID) come with T016, and the per-user cache with T041.
"""

from typing import Any, Literal

from mcp.server.mcpserver import Context

from giu_cms_mcp.parsers.home import HOME_PATH, Course, parse_current_courses
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.errors import cms_errors


def register(server: GiuServer) -> None:
    """Add the course tools to `server`."""

    @server.tool()
    async def list_courses(
        ctx: Context[ServerState, Any], season: Literal["current"] = "current"
    ) -> str:
        """List the student's courses in the current season.

        Returns a Markdown table with each course's code, name, courseId,
        seasonId and whether it is active (a dropped course shows as not
        active). Use the courseId and seasonId to open a course. Call this
        first when the student mentions a course or asks what they're taking.
        """
        user = user_context(ctx)
        with cms_errors("The CMS home page with the course list was not found."):
            response = await user.cms_get(HOME_PATH)
            response.raise_for_status()
            courses = parse_current_courses(response.text)
        return format_courses(courses)


def format_courses(courses: list[Course]) -> str:
    """The course list as Markdown: a heading, then a table, or a short note if empty."""
    if not courses:
        return "## Current courses\n\nNo courses in the current season."
    seasons = ", ".join(str(s) for s in dict.fromkeys(c.season_id for c in courses))
    lines = [
        f"## Current courses (seasonId: {seasons})",
        "",
        "| Code | Name | courseId | seasonId | Active |",
        "|---|---|---|---|---|",
    ]
    for course in courses:
        active = "yes" if course.active else f"no ({_cell(course.status)})"
        lines.append(
            f"| {_cell(course.code)} | {_cell(course.name)} | {course.course_id} "
            f"| {course.season_id} | {active} |"
        )
    return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|")
