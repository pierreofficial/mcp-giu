"""Parse one course's grades on the portal's grades page (`CheckGrade_m.aspx`, T097).

After the course list `ContentPlaceHolder1_smCrsLst` posts back a course
(T096), the page shows that course's quiz and assignment grades in the table
inside the row `ContentPlaceHolder1_nttTr`: a header row of `td` cells (their
text in `<strong>`), **Quiz/Assignment**, **Element Name**, **Grade** and
**Prof./Lecturer/TA**, then one row per graded item. Columns are found by
header text, and every one is returned (T097 Q1). The grade cell is kept as the
portal shows it (`8.5 / 10`, for example; `/ 10` when it isn't graded yet). The
quiz or assignment is filled only on the first row of its group. The structure is the one recorded in
the supervised check of T096 (docs/engineering/cms-reference.md#detail-pages-structure-only);
only the header row was seen live, so data rows are assumed to be four `td`
cells, as the synthetic fake portal serves them.

The answer must show the course that was chosen as the list's selected option;
anything else (no grade row, a missing or extra column, a row with another
number of cells, another course selected) means the page changed:
`LayoutChanged`. A table with only its header row means no grades are
published for the course yet (not seen live).
"""

from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "portal course grades"
COURSE_GRADES_PATH = "/GIUb/EXTStudent/CheckGrade_m.aspx"
COURSE_LIST_TARGET = "ctl00$ContentPlaceHolder1$smCrsLst"
"""The course list's name: the `__EVENTTARGET` of its postback (T096)."""

_COURSE_LIST_ID = "ContentPlaceHolder1_smCrsLst"
_GRADE_ROW_ID = "ContentPlaceHolder1_nttTr"
_KIND = "Quiz/Assignment"
_ELEMENT = "Element Name"
_GRADE = "Grade"
_STAFF = "Prof./Lecturer/TA"
COLUMNS = (_KIND, _ELEMENT, _GRADE, _STAFF)
"""The grade table's columns, in the order the tool shows them."""


@dataclass(frozen=True)
class GradeItem:
    """One graded quiz or assignment, every column as the portal shows it."""

    kind: str
    """Quiz/Assignment: what kind of item it is."""
    element: str
    """Element Name: the item, for example `Quiz 1`."""
    grade: str
    """Grade, as shown (may be empty)."""
    staff: str
    """Prof./Lecturer/TA who graded it."""


def parse_course_grades(html: str, course_value: str) -> list[GradeItem]:
    """The grade rows of the course whose option value is `course_value`, in the
    portal's order; empty when none are published.

    Raises `LayoutChanged` when the page doesn't have the expected structure or
    shows another course.
    """
    soup = BeautifulSoup(html, "lxml")
    if _selected(soup) != course_value:
        raise LayoutChanged(PAGE)
    row = soup.find("tr", id=_GRADE_ROW_ID)
    if not isinstance(row, Tag):
        raise LayoutChanged(PAGE)
    table = row.find("table")
    if not isinstance(table, Tag):
        raise LayoutChanged(PAGE)
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if sorted(headers) != sorted(COLUMNS):
        raise LayoutChanged(PAGE)
    index = [headers.index(column) for column in COLUMNS]
    items = []
    for item in rows[1:]:
        cells = [text(cell) for cell in item.find_all(["th", "td"])]
        if len(cells) != len(headers):
            raise LayoutChanged(PAGE)
        kind, element, grade, staff = (cells[i] for i in index)
        if not element:
            raise LayoutChanged(PAGE)
        items.append(GradeItem(kind, element, grade, staff))
    return items


def _selected(soup: BeautifulSoup) -> str | None:
    """The value of the course list's selected option, or None."""
    course_list = soup.find("select", id=_COURSE_LIST_ID)
    if not isinstance(course_list, Tag):
        return None
    for option in course_list.find_all("option"):
        if option.has_attr("selected"):
            value = option.get("value")
            return value if isinstance(value, str) else text(option)
    return None
