"""`get_attendance_detail` (P11 R14, user story 7; T098).

Reads the student portal's attendance page
(`ClassAttendance_ViewStudentAttendance_b.aspx`), matches `course` to one
option of its course dropdown (`DDL_Courses`) and chooses it: the read-only
dropdown postback of T096 (D16), a GET and one POST. The answer lists each
session recorded for that course with its date, type and whether the student
attended, counts the absences by session type, and gives the course's warning
level from the same page (T091).

`course` is matched against the dropdown's labels (`Season - CODE - Name`) like
other course arguments: the whole label, the exact code, the exact name, then
part of the label, case-insensitive. No match is `not_found` and several are
`ambiguous`, listing the portal's courses; neither posts anything (only the
GET is spent). Attendance is not behind grade access (T098 Q1). The page lists
only the sessions recorded so far, not the course's total, so no absence
percentage is given (Q2).

The result is cached per user and course for 30 minutes, like the warnings
(T091 Q3); `refresh: true` reads the portal again. Errors are not cached.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.attendance_detail import (
    ATTENDANCE_DETAIL_PATH,
    COURSE_DROPDOWN,
    AttendanceDetail,
    CourseOption,
    course_option,
    parse_attendance_detail,
)
from giu_cms_mcp.portal.client import PortalSelectionError
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.attendance_warnings import (
    ATTENDANCE_WARNINGS_TTL,
    FACULTY,
    UPDATE_NOTE,
    level_meaning,
)
from giu_cms_mcp.tools.output import (
    Markdown,
    code,
    compose,
    heading,
    portal_errors,
    table,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

ATTENDANCE_DETAIL_TTL = ATTENDANCE_WARNINGS_TTL
ATTENDANCE_DETAIL_KEY_PREFIX = "portal:attendance_detail:"
NO_SESSIONS = "No sessions are recorded for this course yet."
NO_WARNING = "No attendance warning for this course."
NO_PERCENTAGE = (
    "_The portal lists only the sessions recorded so far, not the course's total, "
    "so no absence percentage is given._"
)
NO_COURSES = "The student portal's attendance page lists no courses."
_SHOWN_LENGTH = 60
_WORD = re.compile(r"[^\W_]+")
_DETAIL = TypeAdapter(AttendanceDetail)


def register(server: GiuServer) -> None:
    """Add the attendance detail tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_attendance_detail(
        ctx: Context[ServerState, Any], course: str, refresh: bool = False
    ) -> str:
        """Show the student's attendance in one course, session by session, from
        the student portal.

        course is a course code (such as CSEN 401) or part of the course's name,
        as listed on the portal's attendance page. The reply lists each session
        recorded so far with its date, type (lecture, tutorial, practical, ...)
        and whether the student attended or was absent, the number of absences
        per session type, and the course's attendance warning level if it has
        one (3 means dropped from the course). The portal doesn't show the
        course's total number of sessions, so there is no absence percentage;
        don't compute one. An unknown course returns not_found and several
        matches return ambiguous, each listing the portal's courses.

        The result is cached for 30 minutes; a cached result says how old it is,
        and refresh: true reads the portal again.
        """
        query = _query(course)
        user = user_context(ctx, refresh=refresh)
        detail = await read_attendance_detail(user, query)
        return format_attendance_detail(detail.value, cached_age=detail.age)


async def read_attendance_detail(
    user: UserContext, query: str
) -> Cached[AttendanceDetail]:
    """The attendance of the course `query` names, cached per user and course.

    Raises `ToolError`: `not_found` or `ambiguous` for the course, and the
    portal errors of `portal_errors`.
    """

    async def read() -> AttendanceDetail:
        picker = _Picker(query)
        try:
            response = await user.portal_select(
                ATTENDANCE_DETAIL_PATH, (COURSE_DROPDOWN, picker)
            )
        except PortalSelectionError as error:
            raise picker.error(error.options) from None
        try:
            assert picker.chosen is not None
            return parse_attendance_detail(response.text, picker.chosen)
        finally:
            response.close()

    key = ATTENDANCE_DETAIL_KEY_PREFIX + _words(query)
    with portal_errors():
        return await user.cached(key, ATTENDANCE_DETAIL_TTL, _DETAIL, read)


def match_courses(query: str, courses: Sequence[CourseOption]) -> list[CourseOption]:
    """The courses `query` names; the first step that matches anything decides.

    1. the whole label; 2. the exact code (letters and digits only); 3. the
    exact name; 4. part of the label (`code name` and the season), as words.
    """
    words = _words(query)
    if not words:
        return []
    compact = words.replace(" ", "")
    steps: tuple[Callable[[CourseOption], bool], ...] = (
        lambda c: _words(c.label) == words,
        lambda c: bool(c.code) and _compact(c.code) == compact,
        lambda c: _words(c.name) == words,
        lambda c: words in _words(c.label),
    )
    for step in steps:
        found = [c for c in courses if step(c)]
        if found:
            return found
    return []


class _Picker:
    """The chooser for `DDL_Courses`: picks the one course `query` names.

    With no match or several, it picks nothing, so the client posts nothing,
    and `error` explains which.
    """

    def __init__(self, query: str) -> None:
        self.query = query
        self.chosen: CourseOption | None = None
        self.matches: list[CourseOption] = []

    def __call__(self, options: Sequence[Option]) -> str | None:
        courses = _courses(options)
        self.matches = match_courses(self.query, courses)
        if len(self.matches) != 1:
            return None
        self.chosen = self.matches[0]
        return self.chosen.value

    def error(self, options: Sequence[Option]) -> ToolError:
        courses = _courses(options)
        shown = _shown(self.query)
        if not courses:
            return tool_error("not_found", NO_COURSES)
        listed = table(["Course"], [[c.label] for c in courses])
        if len(self.matches) > 1:
            return tool_error(
                "ambiguous",
                f"{shown} matches {len(self.matches)} courses on the student "
                "portal's attendance page, so none was picked. Ask which one is "
                "meant, then call again with its full label as course:\n\n"
                + table(["Course"], [[c.label] for c in self.matches]),
            )
        return tool_error(
            "not_found",
            f"No course on the student portal's attendance page matches {shown}. "
            "Its courses are:\n\n" + listed,
        )


def format_attendance_detail(
    detail: AttendanceDetail, *, cached_age: timedelta | None = None
) -> str:
    """The attendance as Markdown; see `get_attendance_detail`."""
    course = detail.course
    title = f"Attendance \N{EN DASH} {course.code} {course.name}".rstrip()
    if course.season:
        title += f" ({course.season})"
    warning = NO_WARNING
    if detail.warning_level is not None:
        level = detail.warning_level
        warning = (
            f"**Attendance warning:** level {level}, {level_meaning(level)}. {FACULTY}"
        )
    if not detail.sessions:
        return compose(
            heading(title), NO_SESSIONS, warning, UPDATE_NOTE, cached_age=cached_age
        )

    sessions = detail.sessions
    absent = sum(s.absent for s in sessions)
    summary = f"Absent from {absent} of {len(sessions)} recorded sessions."
    return compose(
        heading(title),
        summary,
        warning,
        _by_type(detail),
        _session_table(detail),
        NO_PERCENTAGE,
        UPDATE_NOTE,
        cached_age=cached_age,
    )


def _by_type(detail: AttendanceDetail) -> Markdown:
    recorded: Counter[str] = Counter()
    absent: Counter[str] = Counter()
    for s in detail.sessions:
        kind = s.kind or "Other"
        recorded[kind] += 1
        absent[kind] += s.absent
    rows: list[list[str | int]] = [
        [kind, recorded[kind], absent[kind]] for kind in sorted(recorded)
    ]
    if len(rows) > 1:
        rows.append(
            [Markdown("**Total**"), sum(recorded.values()), sum(absent.values())]
        )
    return table(["Session type", "Recorded", "Absent"], rows)


def _session_table(detail: AttendanceDetail) -> Markdown:
    # When a description isn't in the usual shape, show it rather than lose it.
    with_description = any(s.day is None or s.kind is None for s in detail.sessions)
    headers = ["#", "Date", "Type", "Attendance"]
    if with_description:
        headers.append("Session")
    rows: list[list[str | int]] = []
    for s in detail.sessions:
        row: list[str | int] = [
            s.number,
            s.day.isoformat() if s.day is not None else "",
            s.kind or "",
            Markdown(f"**{s.attendance}**") if s.absent else s.attendance,
        ]
        if with_description:
            row.append(s.description)
        rows.append(row)
    return table(headers, rows)


def _courses(options: Sequence[Option]) -> list[CourseOption]:
    return [
        course
        for option in options
        if (course := course_option(option.value, option.text)) is not None
    ]


def _query(course: str) -> str:
    query = " ".join(course.split()) if isinstance(course, str) else ""
    if not _words(query):
        raise tool_error(
            "not_found",
            "course must be a course code (such as CSEN 401) or part of a course "
            "name, as listed on the student portal's attendance page.",
        )
    return query


def _words(text: str) -> str:
    """`text` case-folded and NFKC-normalised, as its letters and digits in words."""
    return " ".join(_WORD.findall(unicodedata.normalize("NFKC", text).casefold()))


def _compact(text: str) -> str:
    return _words(text).replace(" ", "")


def _shown(query: str) -> Markdown:
    if len(query) > _SHOWN_LENGTH:
        query = query[: _SHOWN_LENGTH - 1].rstrip() + "\N{HORIZONTAL ELLIPSIS}"
    return code(query)
