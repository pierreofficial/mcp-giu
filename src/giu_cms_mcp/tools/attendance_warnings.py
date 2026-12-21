"""`get_attendance_warnings` (P11 R6, T091).

Reads the student portal's attendance page once
(`ClassAttendance_ViewStudentAttendance_b.aspx`, a plain GET) and lists each
course with an attendance warning and its level. The season label the portal
shows on every row is the heading when every row has the same one, and a column
otherwise. The tool explains the levels only, then sends the student to their
faculty: no advice beyond what the portal says (T091 Q2).

The result is cached per user for 30 minutes (T091 Q3, D16 decision 6); a cached
result ends with how old it is and `refresh: true` reads the portal again.
Errors are not cached.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.attendance_warnings import (
    ATTENDANCE_WARNINGS_PATH,
    AttendanceWarning,
    parse_attendance_warnings,
)
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import compose, heading, portal_errors, table
from giu_cms_mcp.user_context import Cached, UserContext

ATTENDANCE_WARNINGS_TTL = timedelta(minutes=30)
ATTENDANCE_WARNINGS_KEY = "portal:attendance_warnings"
NO_WARNINGS = "No attendance warnings."
FACULTY = "Check with your faculty about any warning."
UPDATE_NOTE = "_The portal updates within about an hour of the teacher's entry._"
_MEANINGS = {
    1: "First warning",
    2: "Second warning",
    3: "Dropped from the course (more than 25% absence)",
}
_WARNINGS = TypeAdapter(list[AttendanceWarning])


def register(server: GiuServer) -> None:
    """Add the attendance warnings tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_attendance_warnings(
        ctx: Context[ServerState, Any], refresh: bool = False
    ) -> str:
        """List the courses where the student has an attendance warning, from the
        student portal.

        Each row has the course code, its name, the warning level and what the
        level means: 1 is a first warning, 2 a second warning, and 3 means the
        student is dropped from the course (more than 25% absence). With no
        warnings, the reply says so. The portal updates within about an hour of
        the teacher entering attendance.

        The result is cached for 30 minutes; a cached result says how old it is,
        and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        warnings = await read_attendance_warnings(user)
        return format_attendance_warnings(warnings.value, cached_age=warnings.age)


async def read_attendance_warnings(
    user: UserContext,
) -> Cached[list[AttendanceWarning]]:
    """The attendance warnings, cached per user for `ATTENDANCE_WARNINGS_TTL`.

    Raises `ToolError` for portal errors (`portal_errors`).
    """

    async def read() -> list[AttendanceWarning]:
        response = await user.portal_get(ATTENDANCE_WARNINGS_PATH)
        try:
            return parse_attendance_warnings(response.text)
        finally:
            response.close()

    with portal_errors():
        return await user.cached(
            ATTENDANCE_WARNINGS_KEY, ATTENDANCE_WARNINGS_TTL, _WARNINGS, read
        )


def format_attendance_warnings(
    warnings: Sequence[AttendanceWarning], *, cached_age: timedelta | None = None
) -> str:
    """The warnings as Markdown; see `get_attendance_warnings`."""
    if not warnings:
        return compose(
            heading("Attendance warnings"),
            NO_WARNINGS,
            UPDATE_NOTE,
            cached_age=cached_age,
        )
    seasons = {w.settings_title for w in warnings}
    one_season = len(seasons) == 1
    title = "Attendance warnings"
    if one_season and (season := next(iter(seasons))):
        title = f"Attendance warnings \N{EN DASH} {season}"
    headers = ["Code", "Course", "Level", "Meaning"]
    if not one_season:
        headers.insert(0, "Season")
    rows: list[list[str | int]] = []
    for w in warnings:
        row: list[str | int] = [w.code, w.name, w.level, level_meaning(w.level)]
        if not one_season:
            row.insert(0, w.settings_title)
        rows.append(row)
    return compose(
        heading(title),
        table(headers, rows),
        FACULTY,
        UPDATE_NOTE,
        cached_age=cached_age,
    )


def level_meaning(level: int) -> str:
    """What an `AbsenceLevel` means, in the portal's terms."""
    return _MEANINGS.get(level, f"Level {level}, not explained by the portal")
