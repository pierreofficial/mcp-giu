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

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import Course, parse_course_table
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "home"
HOME_PATH = "/apps/student/HomePageStn.aspx"

_COURSE_LINK = re.compile(r"CourseViewStn\.aspx\?", re.IGNORECASE)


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
    return parse_course_table(table, PAGE)
