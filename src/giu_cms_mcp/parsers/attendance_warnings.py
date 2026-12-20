"""Parse the portal's attendance warnings (`ClassAttendance_ViewStudentAttendance_b.aspx`).

The warnings are one ASP.NET DataGrid, `DG_AbsenceReport`, whose first row is
its header, written as `td` cells: **SettingsTitle** (the season label, such as
`Winter 2026 ...`), **Code**, **Name** and **AbsenceLevel** (a digit: 1 first
warning, 2 second warning, 3 dropped from the course). Columns are found by
header text (docs/engineering/cms-reference.md#student-portal-attendance-warnings).

No warnings is the table with only its header row, or no table and a "no
warnings" message on the page. No table and no such message, a missing column,
or a level that isn't a whole number means the page changed: `LayoutChanged`.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "attendance warnings"
ATTENDANCE_WARNINGS_PATH = (
    "/GIUb/EXTStudent/ClassAttendance_ViewStudentAttendance_b.aspx"
)

_TABLE_ID = "DG_AbsenceReport"
_SETTINGS = "SettingsTitle"
_CODE = "Code"
_NAME = "Name"
_LEVEL = "AbsenceLevel"
_COLUMNS = (_SETTINGS, _CODE, _NAME, _LEVEL)
_NO_WARNINGS = re.compile(
    r"\bno\s+(?:(?:absence|attendance)\s+)?(?:warnings?|records?|data)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class AttendanceWarning:
    """One row of `DG_AbsenceReport`: a course with an attendance warning."""

    settings_title: str
    """The season label the portal shows, as is."""
    code: str
    name: str
    level: int
    """1 first warning, 2 second warning, 3 dropped from the course."""


def parse_attendance_warnings(html: str) -> list[AttendanceWarning]:
    """The warnings, in the portal's order; an empty list when there are none.

    Raises `LayoutChanged` when the table or a column is missing, or a value
    isn't the expected shape.
    """
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", id=_TABLE_ID)
    if not isinstance(table, Tag):
        if _NO_WARNINGS.search(text(soup)):
            return []
        raise LayoutChanged(PAGE)
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(column not in headers for column in _COLUMNS):
        raise LayoutChanged(PAGE)
    index = {column: headers.index(column) for column in _COLUMNS}
    warnings = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all(["th", "td"])]
        if not any(cells):
            continue
        if len(cells) != len(headers):
            raise LayoutChanged(PAGE)
        code, level = cells[index[_CODE]], cells[index[_LEVEL]]
        if not code or not level.isascii() or not level.isdigit():
            raise LayoutChanged(PAGE)
        warnings.append(
            AttendanceWarning(
                settings_title=cells[index[_SETTINGS]],
                code=code,
                name=cells[index[_NAME]],
                level=int(level),
            )
        )
    return warnings
