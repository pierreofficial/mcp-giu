"""Parse every season's courses from the all-courses page (`ViewAllCourseStn.aspx`).

The page has one card per season, in no particular order. Each card has a
header `div.menu-header-title` reading `Season : {seasonId} , Title: {title}`,
a right-hand `div.menu-header-title.text-right` that says "Current Season" on
the current season's card only, and a course table whose ID ends with
`GridView1_{n}` (Name, Active, ID, SeasonId). "Active" means not dropped, in
every season (docs/engineering/cms-reference.md#all-courses-viewallcoursestnaspx).

A student without any course has no season tables and no course links in the
sidebar; that is an empty list. A missing sidebar, course links without season
tables, a card header that isn't the expected shape, or a row whose SeasonId
differs from its card's means the page changed: `LayoutChanged`.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import (
    Course,
    integer,
    parse_course_table,
    text,
)
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "all courses"
ALL_COURSES_PATH = "/apps/student/ViewAllCourseStn.aspx"

_COURSE_LINK = re.compile(r"CourseViewStn\.aspx\?", re.IGNORECASE)
_SEASON_TABLE = re.compile(r"GridView1_\d+$")
# "Season : 70 , Title: Winter 2026"
_SEASON_HEADER = re.compile(
    r"^Season\s*:\s*(?P<id>\S+?)\s*(?:,\s*Title\s*:\s*(?P<title>.*?))?$"
)
_CURRENT = "current season"


@dataclass(frozen=True)
class Season:
    """One season on the all-courses page, with the student's courses in it."""

    season_id: int
    title: str
    """The CMS's season title, for example `Winter 2026`; may be empty."""
    current: bool
    """True for the card the CMS labels "Current Season"."""
    courses: tuple[Course, ...]


def parse_all_courses(html: str) -> list[Season]:
    """Every season the student has courses in, in the CMS's (unsorted) order.

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing.
    """
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")

    sidebar = soup.select_one("ul.vertical-nav-menu")
    if sidebar is None:
        raise LayoutChanged(PAGE)
    tables = soup.find_all(
        "table", id=lambda value: bool(value) and bool(_SEASON_TABLE.search(value))
    )
    if not tables:
        if sidebar.find("a", href=_COURSE_LINK) is not None:
            raise LayoutChanged(PAGE)
        return []

    seasons = []
    for table in tables:
        season_id, title, current = _card_header(table)
        courses = parse_course_table(table, PAGE)
        if any(course.season_id != season_id for course in courses):
            raise LayoutChanged(PAGE)
        seasons.append(Season(season_id, title, current, tuple(courses)))
    if len({season.season_id for season in seasons}) != len(seasons):
        raise LayoutChanged(PAGE)
    return seasons


def _card_header(table: Tag) -> tuple[int, str, bool]:
    """The season ID, title and current flag from the header of `table`'s card."""
    card = table.find_parent("div", class_="card")
    if card is None:
        raise LayoutChanged(PAGE)
    titles = card.select("div.menu-header-title")
    left = [t for t in titles if "text-right" not in t.get_attribute_list("class")]
    right = [t for t in titles if "text-right" in t.get_attribute_list("class")]
    if len(left) != 1 or len(right) > 1:
        raise LayoutChanged(PAGE)
    header = _SEASON_HEADER.match(text(left[0]))
    if header is None:
        raise LayoutChanged(PAGE)
    season_id = integer(header["id"], PAGE)
    current = bool(right) and text(right[0]).casefold() == _CURRENT
    return season_id, header["title"] or "", current
