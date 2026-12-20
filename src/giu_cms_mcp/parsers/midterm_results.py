"""Parse the portal's midterm results page (`CheckGrade_m.aspx`, T093).

A plain GET, with no course selected, shows one table, `ContentPlaceHolder1_midDg`:
a header row of `td` cells, **Course** and **Percentage**, then one row per
course. The course cell is the portal's full course label; the percentage is a
decimal with no `%` sign (four decimals live, 2026-12-21). Columns are found by
header text (docs/engineering/cms-reference.md#student-portal-midterm-results-checkgrade_maspx).

The page also has a course list, `ContentPlaceHolder1_smCrsLst`, whose postback
shows one course's detailed grades: it is never used here. A table with only its
header row, or no table on a page whose course list has no course, means no
midterm results are published yet. A missing table on any other page, a missing
column or a percentage that isn't a number means the page changed:
`LayoutChanged`.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "portal midterm results"
MIDTERM_RESULTS_PATH = "/GIUb/EXTStudent/CheckGrade_m.aspx"

_TABLE_ID = "ContentPlaceHolder1_midDg"
_COURSE_LIST_ID = "ContentPlaceHolder1_smCrsLst"
_COURSE = "Course"
_PERCENTAGE = "Percentage"


@dataclass(frozen=True)
class MidtermResult:
    """One course's midterm result."""

    course: str
    """The portal's course label, as shown."""
    percentage: Decimal | None
    """As the portal shows it; `None` for an empty cell."""


def parse_midterm_results(html: str) -> list[MidtermResult]:
    """The page's rows, in the portal's order; empty when none are published.

    Raises `LayoutChanged` when the page doesn't have the expected structure.
    """
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", id=_TABLE_ID)
    if not isinstance(table, Tag):
        if _has_no_courses(soup):
            return []
        raise LayoutChanged(PAGE)
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if headers.count(_COURSE) != 1 or headers.count(_PERCENTAGE) != 1:
        raise LayoutChanged(PAGE)
    course = headers.index(_COURSE)
    percentage = headers.index(_PERCENTAGE)
    results = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all(["th", "td"])]
        if len(cells) != len(headers) or not cells[course]:
            raise LayoutChanged(PAGE)
        results.append(MidtermResult(cells[course], _percentage(cells[percentage])))
    return results


def _has_no_courses(soup: BeautifulSoup) -> bool:
    """The page's course list is there, with no course in it."""
    course_list = soup.find("select", id=_COURSE_LIST_ID)
    if not isinstance(course_list, Tag):
        return False
    return not any(
        str(option.get("value", "")).strip()
        for option in course_list.find_all("option")
    )


def _percentage(value: str) -> Decimal | None:
    number = value.removesuffix("%").strip()
    if not number:
        return None
    if not number.isascii():
        raise LayoutChanged(PAGE)
    try:
        parsed = Decimal(number)
    except InvalidOperation:
        raise LayoutChanged(PAGE) from None
    if not parsed.is_finite():
        raise LayoutChanged(PAGE)
    return parsed
