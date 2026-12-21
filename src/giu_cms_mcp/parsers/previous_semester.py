"""Parse the portal's previous-semester grades page (`CheckGradePreviousSemester_m.aspx`, T100).

The page has two chained dropdowns (T096): the season,
`ctl00$ContentPlaceHolder1$ddl_season`, then the course,
`ctl00$ContentPlaceHolder1$smCrsLst`, whose list is filled by the season's
postback. The structure is the one recorded by T096's supervised layout check
(`tests/fake_portal.py`):

- **After the season** (`parse_season_page`): the season dropdown shows the chosen
  season as selected, the course dropdown lists that season's courses after an
  empty-valued "Choose a Course" placeholder, and `ContentPlaceHolder1_midDg`
  lists each course's midterm percentage, as on `CheckGrade_m.aspx`
  (`parsers.midterm_results`).
- **After the course** (`parse_course_grades`): the course dropdown shows the
  chosen course as selected, and the row `ContentPlaceHolder1_nttTr` holds the
  course's grade table: a header row, **Quiz/Assignment**, **Element Name**,
  **Grade** and **Prof./Lecturer/TA**, then one row per graded item. Columns
  are found by header text. This is the same table as `CheckGrade_m.aspx`'s
  course grades, so T097's `parsers.course_grades` reads it; the course step
  was not checked live (T100 open item).

Anything else (a missing dropdown, the wrong option selected, a missing table
or column, a row with a different number of cells) is `LayoutChanged`.
"""

from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers import course_grades
from giu_cms_mcp.parsers.course_grades import COURSE_LIST_TARGET, GradeItem
from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.midterm_results import MidtermResult, parse_midterm_results

PAGE = "portal previous semester grades"
PREVIOUS_SEMESTER_PATH = "/GIUb/EXTStudent/CheckGradePreviousSemester_m.aspx"
SEASON_TARGET = "ctl00$ContentPlaceHolder1$ddl_season"
COURSE_TARGET = COURSE_LIST_TARGET

_MIDTERM_TABLE_ID = "ContentPlaceHolder1_midDg"


@dataclass(frozen=True)
class SeasonPage:
    """A season's page: its courses (option texts, as shown) and midterm results."""

    courses: list[str]
    midterms: list[MidtermResult]


def parse_season_page(html: str, season: str) -> SeasonPage:
    """The page after choosing the season whose option value is `season`.

    Raises `LayoutChanged` when the page doesn't have the expected structure.
    """
    soup = BeautifulSoup(html, "lxml")
    _check_selected(soup, SEASON_TARGET, season)
    courses = [
        text(option)
        for option in _dropdown(soup, COURSE_TARGET).find_all("option")
        if _option_value(option)
    ]
    if any(not course for course in courses):
        raise LayoutChanged(PAGE)
    midterms: list[MidtermResult] = []
    # Optional: a season page without the midterm table still lists its courses.
    if isinstance(soup.find("table", id=_MIDTERM_TABLE_ID), Tag):
        try:
            midterms = parse_midterm_results(html)
        except LayoutChanged:
            raise LayoutChanged(PAGE) from None
    return SeasonPage(courses, midterms)


def parse_course_grades(html: str, course: str) -> list[GradeItem]:
    """The grade table after choosing the course whose option value is `course`.

    Empty when the table has only its header row. Raises `LayoutChanged` when
    the page doesn't have the expected structure.
    """
    soup = BeautifulSoup(html, "lxml")
    _check_selected(soup, COURSE_TARGET, course)
    try:
        return course_grades.parse_course_grades(html, course)
    except LayoutChanged:
        raise LayoutChanged(PAGE) from None


def _dropdown(soup: BeautifulSoup, name: str) -> Tag:
    found = soup.find_all("select", attrs={"name": name})
    if len(found) != 1 or not isinstance(found[0], Tag):
        raise LayoutChanged(PAGE)
    return found[0]


def _check_selected(soup: BeautifulSoup, name: str, value: str) -> None:
    """The dropdown `name` shows `value` as chosen, as after its postback."""
    options = _dropdown(soup, name).find_all("option")
    selected = [option for option in options if option.has_attr("selected")]
    if len(selected) != 1 or _option_value(selected[0]) != value:
        raise LayoutChanged(PAGE)


def _option_value(option: Tag) -> str:
    # Without a value attribute a browser posts the option's text.
    value = option.get("value")
    return value if isinstance(value, str) else text(option)
