"""Parse one course's attendance on the portal's attendance page (T098).

`ClassAttendance_ViewStudentAttendance_b.aspx` has a course dropdown,
`DDL_Courses`: a placeholder (value `0`), then one option per course, labelled
`Season YYYY - CODE NNN - Course Name`. Choosing a course posts the page back
(T096) and the answer adds `DG_StudentCourseAttendance`, an ASP.NET DataGrid
whose first row is its header, written as `td` cells: **RowNumber**,
**Attendance** (`Attended` or `Absent`) and **SessionDsc**, a description such
as `L01 - CODE NNN - Course Name L - 1XX P001 Practical @2026.10.05 - Regular -
Slot1 - 1h` (docs/engineering/cms-reference.md#student-portal-attendance-detail).
The same answer still has the warnings table, `DG_AbsenceReport` (T091).

The date and the session type (the word before `@`) are read from the
description only when it has that shape; otherwise both are None and the
description is kept as is. A missing table or column, an empty attendance cell,
or a page that shows another course than the one chosen means the page changed:
`LayoutChanged`.
"""

import re
from dataclasses import dataclass
from datetime import date

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.attendance_warnings import (
    ATTENDANCE_WARNINGS_PATH,
    parse_attendance_warnings,
)
from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "attendance detail"
ATTENDANCE_DETAIL_PATH = ATTENDANCE_WARNINGS_PATH
COURSE_DROPDOWN = "DDL_Courses"

_TABLE_ID = "DG_StudentCourseAttendance"
_NUMBER = "RowNumber"
_ATTENDANCE = "Attendance"
_DESCRIPTION = "SessionDsc"
_PLACEHOLDER_VALUES = frozenset({"", "0"})
_NO_SESSIONS = re.compile(
    r"\bno\s+(?:(?:attendance|session)\s+)?(?:records?|data|sessions?)\b", re.IGNORECASE
)
_CODE = re.compile(r"^[A-Za-z]{2,}\s*-?\s*\d")
_WHEN = re.compile(
    r"(?:^|\s)(?P<kind>[A-Za-z]+)\s*@\s*(?P<year>\d{4})\.(?P<month>\d{1,2})\.(?P<day>\d{1,2})\b"
)


@dataclass(frozen=True)
class CourseOption:
    """One course in `DDL_Courses`: the value posted back and its label's parts.

    `season` and `code` are empty when the label isn't `Season - CODE - Name`;
    `name` is then the whole label.
    """

    value: str
    label: str
    season: str
    code: str
    name: str


@dataclass(frozen=True)
class Session:
    """One row of `DG_StudentCourseAttendance`."""

    number: int
    attendance: str
    """The portal's word, as is (`Attended`, `Absent`)."""
    description: str
    """`SessionDsc`, whitespace collapsed."""
    day: date | None
    kind: str | None
    """The session type (`Lecture`, `Tutorial`, `Practical`, ...), as the portal writes it."""

    @property
    def absent(self) -> bool:
        return self.attendance.casefold() == "absent"


@dataclass(frozen=True)
class AttendanceDetail:
    """A course's attendance: its sessions in the portal's order, and its warning."""

    course: CourseOption
    sessions: list[Session]
    warning_level: int | None
    """The course's level in `DG_AbsenceReport` (T091), or None without a warning."""


def course_option(value: str, label: str) -> CourseOption | None:
    """The course of one `DDL_Courses` option, or None for the placeholder."""
    label = " ".join(label.split())
    if value.strip() in _PLACEHOLDER_VALUES or not label:
        return None
    parts = [part.strip() for part in label.split(" - ", 2)]
    if len(parts) == 3 and all(parts) and _CODE.match(parts[1]):
        season, code, name = parts
        return CourseOption(value, label, season, code, name)
    return CourseOption(value, label, "", "", label)


def parse_attendance_detail(html: str, course: CourseOption) -> AttendanceDetail:
    """The attendance of `course`, from the page the portal sent after choosing it.

    Raises `LayoutChanged` when the page doesn't have the expected shape, or
    shows another course than `course` as chosen.
    """
    soup = BeautifulSoup(html, "lxml")
    _check_chosen(soup, course)
    warnings = parse_attendance_warnings(html)
    table = soup.find("table", id=_TABLE_ID)
    if not isinstance(table, Tag):
        if not _NO_SESSIONS.search(text(soup)):
            raise LayoutChanged(PAGE)
        sessions: list[Session] = []
    else:
        sessions = _sessions(table)
    levels = [
        w.level
        for w in warnings
        if course.code and _compact(w.code) == _compact(course.code)
    ]
    in_season = [
        w.level
        for w in warnings
        if course.code
        and _compact(w.code) == _compact(course.code)
        and w.settings_title.casefold().startswith(course.season.casefold())
    ]
    level = max(in_season or levels, default=None)
    return AttendanceDetail(course=course, sessions=sessions, warning_level=level)


def _check_chosen(soup: BeautifulSoup, course: CourseOption) -> None:
    select = soup.find("select", attrs={"name": COURSE_DROPDOWN})
    if not isinstance(select, Tag):
        raise LayoutChanged(PAGE)
    for option in select.find_all("option"):
        if isinstance(option, Tag) and option.has_attr("selected"):
            value = option.get("value")
            chosen = value if isinstance(value, str) else text(option)
            if chosen != course.value:
                raise LayoutChanged(PAGE)


def _sessions(table: Tag) -> list[Session]:
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if _ATTENDANCE not in headers or _DESCRIPTION not in headers:
        raise LayoutChanged(PAGE)
    attendance_at = headers.index(_ATTENDANCE)
    description_at = headers.index(_DESCRIPTION)
    number_at = headers.index(_NUMBER) if _NUMBER in headers else None
    sessions: list[Session] = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all(["th", "td"])]
        if not any(cells):
            continue
        if len(cells) != len(headers):
            raise LayoutChanged(PAGE)
        attendance = cells[attendance_at]
        if not attendance:
            raise LayoutChanged(PAGE)
        number = len(sessions) + 1
        if number_at is not None:
            raw = cells[number_at]
            if raw.isascii() and raw.isdigit():
                number = int(raw)
        description = cells[description_at]
        when, kind = _when(description)
        sessions.append(Session(number, attendance, description, when, kind))
    return sessions


def _when(description: str) -> tuple[date | None, str | None]:
    """The session's date and type from `...Practical @2026.10.05 - ...`, or Nones."""
    found = _WHEN.search(description)
    if found is None:
        return None, None
    try:
        when = date(int(found["year"]), int(found["month"]), int(found["day"]))
    except ValueError:
        return None, None
    return when, found["kind"]


def _compact(code: str) -> str:
    return "".join(code.split()).casefold()
