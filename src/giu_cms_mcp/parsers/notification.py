"""Parse one notification's detail page (`NotificationStn.aspx?id=`).

The feed's "View" button is a postback that redirects here, so the tool GETs
this page directly with the notificationId. The page is the usual student
page (`ul.vertical-nav-menu` sidebar) with one card of labelled fields, each
a `span` whose ID ends with (docs/engineering/cms-reference.md#notification-detail-notificationstnaspxid):

- `HiddenFieldid`: an `input` holding the notificationId;
- `LabelTitle`: the title (the feed's Title);
- `LabelFlagged`: the flag, such as `Normal`;
- `LabelAnnoData`: the summary (the feed's type: `Content`, `Week`,
  `Announcement`, ...);
- `ContentPlaceHoldercontent_desc`: a `div` with the details (the feed's
  Details). It is kept as HTML, like a course's announcements block, and
  converted to Markdown by the tool.

An unknown ID returns the CMS's generic error page: `NotFound`. A missing
element, an ID that isn't a number or an empty title means the page changed:
`LayoutChanged`.
"""

from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import integer, text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "notification"
NOTIFICATION_PATH = "/apps/student/NotificationStn.aspx"


@dataclass(frozen=True)
class NotificationDetail:
    """One notification, as its detail page shows it."""

    notification_id: int
    title: str
    flag: str
    """As the CMS shows it, for example `Normal`; may be empty."""
    summary: str
    """The notification's type, for example `Announcement`; may be empty."""
    details_html: str
    """The inner HTML of the details block; untrusted, convert before showing."""


def notification_path(notification_id: int) -> str:
    """The detail page's path for `notification_id`, with its query string."""
    return f"{NOTIFICATION_PATH}?id={notification_id}"


def parse_notification(html: str) -> NotificationDetail:
    """The notification on its detail page.

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing or not the expected shape.
    """
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")
    if soup.select_one("ul.vertical-nav-menu") is None:
        raise LayoutChanged(PAGE)
    hidden = _by_id_suffix(soup, "HiddenFieldid")
    if hidden.name != "input":
        raise LayoutChanged(PAGE)
    title = text(_by_id_suffix(soup, "LabelTitle"))
    if not title:
        raise LayoutChanged(PAGE)
    return NotificationDetail(
        notification_id=integer(str(hidden.get("value") or ""), PAGE),
        title=title,
        flag=text(_by_id_suffix(soup, "LabelFlagged")),
        summary=text(_by_id_suffix(soup, "LabelAnnoData")),
        details_html=_by_id_suffix(soup, "ContentPlaceHoldercontent_desc")
        .decode_contents()
        .strip(),
    )


def _by_id_suffix(soup: BeautifulSoup, suffix: str) -> Tag:
    """The one element whose ID ends with `suffix` (ASP.NET prefixes the IDs)."""
    found = soup.find_all(id=lambda value: bool(value) and value.endswith(suffix))
    if len(found) != 1:
        raise LayoutChanged(PAGE)
    return found[0]
