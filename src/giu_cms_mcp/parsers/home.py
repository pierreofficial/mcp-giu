"""Parse the student's current courses from the home page (`HomePageStn.aspx`).

The home page lists the current season's courses in a table whose ID ends with
`GridViewcourses`, with the columns Name, Active, Season, ID and SeasonId (and
an unlabelled first column holding a button, which is never used). Every row
of that table belongs to the current season, so its SeasonId is the current
season ID; the course links in the sidebar (`ul.vertical-nav-menu`) carry the
same ID as `sid`. The "Active" column of `ViewAllCourseStn.aspx` can't tell the
current season: it says "Active" for every course that wasn't dropped, in every
season (docs/engineering/cms-reference.md#course-list-sidebar-and-homepagestnaspx).

A student with no current courses has no course table and no course links in
the sidebar; that is an empty list. A missing sidebar, or course links without
the table, means the page changed: `LayoutChanged`.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "home"
HOME_PATH = "/apps/student/HomePageStn.aspx"

_REQUIRED_COLUMNS = ("Name", "Active", "ID", "SeasonId")
_COURSE_LINK = re.compile(r"CourseViewStn\.aspx\?", re.IGNORECASE)
# "(|CSEN 401|) Example Course Name (2617)"
_LABEL = re.compile(r"^\(\|\s*(?P<code>.+?)\s*\|\)\s*(?P<name>.+?)\s*\((?P<id>\d+)\)$")


@dataclass(frozen=True)
class Course:
    """A course in the student's current season."""

    code: str
    name: str
    course_id: int
    season_id: int
    status: str
    """The CMS's "Active" column as shown, for example `Active` or `Canceled`."""

    @property
    def active(self) -> bool:
        return self.status.casefold() == "active"


def parse_current_courses(html: str) -> list[Course]:
    """The current season's courses on the home page, in the CMS's order.

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing.
    """
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")

    sidebar = soup.select_one("ul.vertical-nav-menu")
    if sidebar is None:
        raise LayoutChanged(PAGE)
    table = soup.find(
        "table", id=lambda value: bool(value) and value.endswith("GridViewcourses")
    )
    if not isinstance(table, Tag):
        if sidebar.find("a", href=_COURSE_LINK) is not None:
            raise LayoutChanged(PAGE)
        return []

    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [_text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(column not in headers for column in _REQUIRED_COLUMNS):
        raise LayoutChanged(PAGE)
    column = {name: index for index, name in enumerate(headers)}

    courses = []
    for row in rows[1:]:
        cells = [_text(cell) for cell in row.find_all("td")]
        if len(cells) != len(headers):
            raise LayoutChanged(PAGE)
        label = _LABEL.match(cells[column["Name"]])
        course_id = _integer(cells[column["ID"]])
        season_id = _integer(cells[column["SeasonId"]])
        status = cells[column["Active"]]
        if label is None or not status:
            raise LayoutChanged(PAGE)
        courses.append(
            Course(
                code=label["code"],
                name=label["name"],
                course_id=course_id,
                season_id=season_id,
                status=status,
            )
        )
    return courses


def _text(cell: Tag) -> str:
    return " ".join(cell.get_text(" ").split())


def _integer(text: str) -> int:
    if not text.isascii() or not text.isdigit():
        raise LayoutChanged(PAGE)
    return int(text)
