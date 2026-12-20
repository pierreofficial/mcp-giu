"""Parse the home page (`HomePageStn.aspx`): current courses and unseen content.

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

The "Unviewed Course Content" card has two tabs. "by Courses"
(`div#tab-animated-0`) holds a table ending `GridViewunseen` with
**CourseName** (`(|CODE|) Name (courseId)`) and **UnSeen_Content**
(`unseen / total`), one row per current course. "By Content"
(`div#tab-animated-1`) holds a table ending `GridViewunseencontent` with
**Course**, **Content_Title**, **Type**, **Date** (`M/D/YYYY h:mm:ss AM`) and
**Teacher**: only the last 15 unseen items, newest first. Neither table has
links or content IDs. Reading the page marks nothing seen
(docs/engineering/cms-reference.md#unseen-content-homepagestnaspx).
"""

import re
from dataclasses import dataclass
from datetime import datetime

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import (
    Course,
    course_label,
    integer,
    parse_course_table,
    text,
)
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "home"
HOME_PATH = "/apps/student/HomePageStn.aspx"

_COURSE_LINK = re.compile(r"CourseViewStn\.aspx\?", re.IGNORECASE)

_COUNTS_TABLE = "GridViewunseen"
_COUNTS_PANE = "tab-animated-0"
_ITEMS_TABLE = "GridViewunseencontent"
_ITEMS_PANE = "tab-animated-1"
_COUNTS_COLUMNS = ("CourseName", "UnSeen_Content")
_ITEMS_COLUMNS = ("Course", "Content_Title", "Type", "Date", "Teacher")
_COUNT = re.compile(r"^(?P<unseen>\d+)\s*/\s*(?P<total>\d+)$")
_DATE_FORMAT = "%m/%d/%Y %I:%M:%S %p"


@dataclass(frozen=True)
class CourseUnseen:
    """One current course's count of content the student hasn't opened."""

    course_code: str
    course_name: str
    course_id: int
    unseen: int
    total: int
    """Every content item of the course, seen or not."""


@dataclass(frozen=True)
class UnseenItem:
    """One of the latest unseen content items.

    The CMS gives no content ID or week: the title is the item's title on the
    course page without its `{n} - ` prefix.
    """

    course_code: str
    course_name: str
    course_id: int
    title: str
    type: str
    """As the CMS shows it, for example `Lecture slides` or `Quiz`."""
    posted_at: datetime
    """As shown by the CMS, with no time zone."""
    teacher: str
    """The staff account the CMS shows, as given."""


@dataclass(frozen=True)
class UnseenContent:
    """The home page's unseen content."""

    courses: tuple[CourseUnseen, ...]
    """Per current course, in the CMS's order."""
    latest: tuple[UnseenItem, ...]
    """The CMS's latest unseen items (at most 15 seen live), newest first."""


def parse_current_courses(html: str) -> list[Course]:
    """The current season's courses on the home page, in the CMS's order.

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing.
    """
    soup = _soup(html)
    sidebar = _sidebar(soup)
    table = _table(soup, "GridViewcourses")
    if table is None:
        if sidebar.find("a", href=_COURSE_LINK) is not None:
            raise LayoutChanged(PAGE)
        return []
    return parse_course_table(table, PAGE)


def parse_unseen(html: str) -> UnseenContent:
    """The unseen-content counts per course and the latest unseen items.

    A table the CMS leaves out is read as having no rows, but only where that
    is what an empty list looks like: the student has no current courses, or
    its tab is there with no table in it. Raises `NotFound` for the CMS's error
    page and `LayoutChanged` when an element the parser needs is missing or the
    two tables disagree.
    """
    soup = _soup(html)
    sidebar = _sidebar(soup)
    has_courses = (
        _table(soup, "GridViewcourses") is not None
        or sidebar.find("a", href=_COURSE_LINK) is not None
    )
    counts_table = _table(soup, _COUNTS_TABLE)
    items_table = _table(soup, _ITEMS_TABLE)
    if counts_table is None:
        _check_left_out(soup, _COUNTS_PANE, has_courses)
    if items_table is None:
        _check_left_out(soup, _ITEMS_PANE, has_courses)

    courses = () if counts_table is None else _counts(counts_table)
    latest = () if items_table is None else _items(items_table)
    if latest and counts_table is None:
        raise LayoutChanged(PAGE)
    if items_table is None and any(course.unseen for course in courses):
        raise LayoutChanged(PAGE)
    return UnseenContent(courses=courses, latest=latest)


def _soup(html: str) -> BeautifulSoup:
    if is_error_page(html):
        raise NotFound()
    return BeautifulSoup(html, "lxml")


def _sidebar(soup: BeautifulSoup) -> Tag:
    sidebar = soup.select_one("ul.vertical-nav-menu")
    if sidebar is None:
        raise LayoutChanged(PAGE)
    return sidebar


def _table(soup: BeautifulSoup, suffix: str) -> Tag | None:
    table = soup.find("table", id=lambda value: bool(value) and value.endswith(suffix))
    return table if isinstance(table, Tag) else None


def _check_left_out(soup: BeautifulSoup, pane_id: str, has_courses: bool) -> None:
    """A missing table is fine with no current courses or an empty tab, else `LayoutChanged`."""
    if not has_courses:
        return
    pane = soup.find("div", id=pane_id)
    if not isinstance(pane, Tag) or pane.find("table") is not None:
        raise LayoutChanged(PAGE)


def _rows(
    table: Tag, columns: tuple[str, ...]
) -> tuple[dict[str, int], list[list[str]]]:
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(headers.count(name) != 1 for name in columns):
        raise LayoutChanged(PAGE)
    cells = []
    for row in rows[1:]:
        values = [text(cell) for cell in row.find_all("td")]
        if len(values) != len(headers):
            raise LayoutChanged(PAGE)
        cells.append(values)
    return {name: index for index, name in enumerate(headers)}, cells


def _counts(table: Tag) -> tuple[CourseUnseen, ...]:
    column, rows = _rows(table, _COUNTS_COLUMNS)
    courses = []
    for cells in rows:
        code, name, course_id = course_label(cells[column["CourseName"]], PAGE)
        count = _COUNT.match(cells[column["UnSeen_Content"]])
        if count is None:
            raise LayoutChanged(PAGE)
        unseen = integer(count["unseen"], PAGE)
        total = integer(count["total"], PAGE)
        if unseen > total:
            raise LayoutChanged(PAGE)
        courses.append(CourseUnseen(code, name, course_id, unseen, total))
    return tuple(courses)


def _items(table: Tag) -> tuple[UnseenItem, ...]:
    column, rows = _rows(table, _ITEMS_COLUMNS)
    items = []
    for cells in rows:
        code, name, course_id = course_label(cells[column["Course"]], PAGE)
        title = cells[column["Content_Title"]]
        kind = cells[column["Type"]]
        if not title or not kind:
            raise LayoutChanged(PAGE)
        try:
            posted_at = datetime.strptime(cells[column["Date"]], _DATE_FORMAT)
        except ValueError:
            raise LayoutChanged(PAGE) from None
        items.append(
            UnseenItem(
                course_code=code,
                course_name=name,
                course_id=course_id,
                title=title,
                type=kind,
                posted_at=posted_at,
                teacher=cells[column["Teacher"]],
            )
        )
    return tuple(items)
