"""Parse the notification feed (`AllNotification.aspx`).

The feed is one table, ID ending `grv_CourseContentCount`, with every row in
the HTML (about 30, newest first; no paging). Its header row is an unlabelled
button column ("View", a postback that is never used), then **Title**,
**Announcement** (which holds the type: `Content`, `Week`, `Announcement`, ...),
**Details**, **Date** (`M/D/YYYY h:mm:ss AM`), **username** (the poster),
**Course** (`(|CODE|) Name (courseId)`), **Season** (the seasonId) and **ID**
(the notificationId, which `NotificationStn.aspx?id=` takes). Columns are found
by header text (docs/engineering/cms-reference.md#notification-feed-allnotificationaspx).

A table with only its header row is an empty feed. A missing sidebar or table,
a missing column, or a value that isn't the expected shape means the page
changed: `LayoutChanged`.
"""

from dataclasses import dataclass
from datetime import datetime

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import course_label, integer, text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "notifications"
NOTIFICATIONS_PATH = "/apps/student/AllNotification.aspx"

_TITLE = "Title"
_TYPE = "Announcement"
_DETAILS = "Details"
_DATE = "Date"
_POSTER = "username"
_COURSE = "Course"
_SEASON = "Season"
_ID = "ID"
_COLUMNS = (_TITLE, _TYPE, _DETAILS, _DATE, _POSTER, _COURSE, _SEASON, _ID)
_DATE_FORMAT = "%m/%d/%Y %I:%M:%S %p"


@dataclass(frozen=True)
class Notification:
    """One row of the notification feed."""

    notification_id: int
    title: str
    type: str
    """As the CMS shows it, for example `Content`, `Week` or `Announcement`."""
    details: str
    """The CMS's one-line description, for example which week was added."""
    posted_at: datetime
    """As shown by the CMS, with no time zone."""
    poster: str
    course_code: str
    course_name: str
    course_id: int
    season_id: int


def parse_notifications(html: str) -> list[Notification]:
    """The feed's rows, in the CMS's order (newest first).

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing.
    """
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")
    if soup.select_one("ul.vertical-nav-menu") is None:
        raise LayoutChanged(PAGE)
    table = soup.find(
        "table",
        id=lambda value: bool(value) and value.endswith("grv_CourseContentCount"),
    )
    if not isinstance(table, Tag):
        raise LayoutChanged(PAGE)
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(headers.count(column) != 1 for column in _COLUMNS):
        raise LayoutChanged(PAGE)
    column = {name: index for index, name in enumerate(headers)}
    return [_row(row, column, len(headers)) for row in rows[1:]]


def _row(row: Tag, column: dict[str, int], width: int) -> Notification:
    cells = [text(cell) for cell in row.find_all("td")]
    if len(cells) != width:
        raise LayoutChanged(PAGE)
    code, name, course_id = course_label(cells[column[_COURSE]], PAGE)
    title = cells[column[_TITLE]]
    kind = cells[column[_TYPE]]
    if not title or not kind:
        raise LayoutChanged(PAGE)
    try:
        posted_at = datetime.strptime(cells[column[_DATE]], _DATE_FORMAT)
    except ValueError:
        raise LayoutChanged(PAGE) from None
    return Notification(
        notification_id=integer(cells[column[_ID]], PAGE),
        title=title,
        type=kind,
        details=cells[column[_DETAILS]],
        posted_at=posted_at,
        poster=cells[column[_POSTER]],
        course_code=code,
        course_name=name,
        course_id=course_id,
        season_id=integer(cells[column[_SEASON]], PAGE),
    )
