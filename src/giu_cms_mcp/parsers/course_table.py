"""The CMS's course tables: the home page's current courses and the all-courses page's seasons.

Both tables have an unlabelled button column, then Name, Active, ID and SeasonId
(the home page adds a Season column). Columns are found by header text; a name
is `(|CODE|) Name (courseId)` (docs/engineering/cms-reference.md#pages).
"""

import re
from dataclasses import dataclass

from bs4 import Tag

from giu_cms_mcp.parsers.errors import LayoutChanged

_REQUIRED_COLUMNS = ("Name", "Active", "ID", "SeasonId")
# "(|CSEN 401|) Example Course Name (2617)"
_LABEL = re.compile(r"^\(\|\s*(?P<code>.+?)\s*\|\)\s*(?P<name>.+?)\s*\((?P<id>\d+)\)$")


@dataclass(frozen=True)
class Course:
    """A course the student took in one season."""

    code: str
    name: str
    course_id: int
    season_id: int
    status: str
    """The CMS's "Active" column as shown, for example `Active` or `Canceled`."""

    @property
    def active(self) -> bool:
        """False for a dropped course. Not whether the season is the current one."""
        return self.status.casefold() == "active"


def parse_course_table(table: Tag, page: str) -> list[Course]:
    """The courses in a course table, in the CMS's order.

    Raises `LayoutChanged(page)` when a column or a value isn't as expected.
    """
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(page)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(column not in headers for column in _REQUIRED_COLUMNS):
        raise LayoutChanged(page)
    column = {name: index for index, name in enumerate(headers)}

    courses = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all("td")]
        if len(cells) != len(headers):
            raise LayoutChanged(page)
        code, name, _ = course_label(cells[column["Name"]], page)
        course_id = integer(cells[column["ID"]], page)
        season_id = integer(cells[column["SeasonId"]], page)
        status = cells[column["Active"]]
        if not status:
            raise LayoutChanged(page)
        courses.append(
            Course(
                code=code,
                name=name,
                course_id=course_id,
                season_id=season_id,
                status=status,
            )
        )
    return courses


def course_label(value: str, page: str) -> tuple[str, str, int]:
    """The code, name and course ID in `(|CODE|) Name (courseId)`, or `LayoutChanged(page)`."""
    label = _LABEL.match(value)
    if label is None:
        raise LayoutChanged(page)
    return label["code"], label["name"], integer(label["id"], page)


def text(element: Tag) -> str:
    """The element's text with whitespace collapsed to single spaces."""
    return " ".join(element.get_text(" ").split())


def integer(value: str, page: str) -> int:
    """A CMS ID: ASCII digits only, or `LayoutChanged(page)`."""
    if not value.isascii() or not value.isdigit():
        raise LayoutChanged(page)
    return int(value)
