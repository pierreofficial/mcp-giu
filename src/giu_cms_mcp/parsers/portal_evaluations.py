"""Parse the portal's evaluation pages: the staff and courses still to evaluate.

`EvaluateStaff_m.aspx` and `EvaluateCourse_m.aspx` each hold one dropdown,
`select#ContentPlaceHolder1_stfIdLst` ("Staff:") and
`select#ContentPlaceHolder1_crsIdLst` ("Current Course Names:"). The first
option is a placeholder with an empty value ("Choose Staff Member", "Choose
Course"); every other option is one staff member or course still to evaluate,
with a numeric value and the name as its text. With nothing pending the
dropdown holds the placeholder only. Choosing an option posts the page back to
open the evaluation form; that postback is blocked (D16), so the parser only
reads the options (docs/engineering/cms-reference.md#evaluation-pages-evaluatestaff_maspx-evaluatecourse_maspx).

A closed evaluation period never reaches the parser: the portal redirects to
`SystemMessage.aspx`, and the client raises `PortalServiceClosed`.
"""

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.errors import LayoutChanged

STAFF_PATH = "/GIUb/EXTStudent/EvaluateStaff_m.aspx"
COURSE_PATH = "/GIUb/EXTStudent/EvaluateCourse_m.aspx"

STAFF_PAGE = "evaluate staff"
COURSE_PAGE = "evaluate course"

_STAFF_SELECT = "ContentPlaceHolder1_stfIdLst"
_COURSE_SELECT = "ContentPlaceHolder1_crsIdLst"


def parse_pending_staff(html: str) -> tuple[str, ...]:
    """The staff members still to evaluate, in the portal's order.

    Raises `LayoutChanged` when the staff dropdown is missing or malformed.
    """
    return _pending(html, _STAFF_SELECT, STAFF_PAGE)


def parse_pending_courses(html: str) -> tuple[str, ...]:
    """The courses still to evaluate, in the portal's order.

    Raises `LayoutChanged` when the course dropdown is missing or malformed.
    """
    return _pending(html, _COURSE_SELECT, COURSE_PAGE)


def _pending(html: str, select_id: str, page: str) -> tuple[str, ...]:
    soup = BeautifulSoup(html, "lxml")
    select = soup.find("select", id=select_id)
    if not isinstance(select, Tag):
        raise LayoutChanged(page)
    options = select.find_all("option")
    if not options or _value(options[0]):
        raise LayoutChanged(page)
    pending = []
    for option in options[1:]:
        name = " ".join(option.get_text().split())
        if not _value(option) or not name:
            raise LayoutChanged(page)
        pending.append(name)
    return tuple(pending)


def _value(option: Tag) -> str:
    value = option.get("value")
    return value.strip() if isinstance(value, str) else ""
