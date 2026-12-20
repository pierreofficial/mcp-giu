"""Parse a course page (`CourseViewStn.aspx?id={courseId}&sid={seasonId}`) into weeks and items.

The page works the same for current and previous seasons. It has the course
label `(|CODE|) Name (courseId)` and the season title in labels whose IDs end
with `LabelCourseName` and `LabelseasonName`, the course and season IDs in
hidden inputs ending with `HiddenFieldcourseid` and `HiddenFieldseasonid`, the
course announcements in an element whose ID ends with `_desc`, the number of
weeks in a label ending with `Labeltotalweeks`, and one `div.weeksdata` per
week (docs/engineering/cms-reference.md#course-page-courseviewstnaspx).

Each week has an `h2` `Week: YYYY-M-D`, an "Announcement" block (hidden when
empty), a "Description" block and its content cards. A card is
`div#content{contentId}` holding `<strong>{n} - {title}</strong> ({type})`,
followed by a description `div`, inside a `div.card-body` that also holds the
download link `a.contentbtn` and the video button `input.vodbutton`. A video
item shows the video button and hides the download link; its `data-url` is the
video's URL. An item without a file has an empty `href`.

The announcements block is returned as HTML; T018 converts it to Markdown.
"""

import re
from dataclasses import dataclass
from datetime import date

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import course_label, integer, text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "course"
COURSE_PAGE_PATH = "/apps/student/CourseViewStn.aspx"

_CARD_ID = re.compile(r"^content([0-9]+)$")
# "Week: 2026-11-30", no zero padding.
_WEEK_HEADING = re.compile(r"^Week\s*:\s*([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})$")
# "3 - Lab 5 manual"
_ITEM_HEADING = re.compile(r"^(?P<number>[0-9]+)\s*-\s*(?P<title>.*)$")
_ITEM_TYPE = re.compile(r"^\((?P<type>.*)\)$")
_UPLOADS = "/Uploads/"
_SEEN = {"yes": True, "no": False}
_BLOCKS = [
    "br", "div", "p", "li", "ul", "ol", "table", "tr", "td", "th", "hr", "pre", "blockquote",
    "h1", "h2", "h3", "h4", "h5", "h6",
]  # fmt: skip


@dataclass(frozen=True)
class ContentItem:
    """One content card in a week."""

    content_id: int
    number: int
    """The number the CMS shows before the title."""
    title: str
    type: str
    """As shown, for example `Lecture slides`, `Assignment` or `VoD`."""
    description: str
    """Plain text with whitespace collapsed; may be empty."""
    file_url: str | None
    """The `/Uploads/...` path of the item's file, or None (no file, or a video)."""
    video_url: str | None
    """The video button's URL for a video item, as the CMS gives it, else None."""
    links: tuple[str, ...]
    """External links in the description (and a download link outside `/Uploads/`), in order."""
    seen: bool | None
    """The CMS's "seen" mark for this student; None if the page doesn't say."""

    @property
    def file_name(self) -> str | None:
        """The last path segment of the file or video URL, for example `GIU_2617_70_9999_1.pdf`."""
        url = self.file_url or self.video_url
        if url is None or not url.startswith(_UPLOADS):
            return None
        return url.rsplit("/", 1)[-1] or None

    @property
    def file_type(self) -> str | None:
        """The file name's extension in lower case, for example `pdf` or `mp4`."""
        name = self.file_name
        if name is None or "." not in name:
            return None
        return name.rsplit(".", 1)[-1].lower() or None


@dataclass(frozen=True)
class Week:
    """One week of a course page."""

    start: date
    """The date in the week's heading."""
    announcement: str
    """The week's announcement as plain text; empty when there is none."""
    description: str
    items: tuple[ContentItem, ...]


@dataclass(frozen=True)
class CoursePage:
    """A course page: the course, its announcements block and its weeks in the CMS's order."""

    course_id: int
    season_id: int
    code: str
    name: str
    season_title: str
    """The CMS's season name, for example `Winter 2026`; may be empty."""
    announcements_html: str
    """The inner HTML of the course announcements block, for T018; may be empty."""
    weeks: tuple[Week, ...]


def course_page_path(course_id: int, season_id: int) -> str:
    """The path of a course page, for the current or a previous season."""
    return f"{COURSE_PAGE_PATH}?id={course_id}&sid={season_id}"


def parse_course_page(html: str) -> CoursePage:
    """The course page's course, announcements, weeks and items.

    Raises `NotFound` for the CMS's error page and `LayoutChanged` when an
    element the parser needs is missing or not the expected shape.
    """
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")

    course_id = _hidden_id(soup, "HiddenFieldcourseid")
    season_id = _hidden_id(soup, "HiddenFieldseasonid")
    code, name, label_id = course_label(
        text(_by_id_suffix(soup, "LabelCourseName")), PAGE
    )
    if label_id != course_id:
        raise LayoutChanged(PAGE)
    season_title = text(_by_id_suffix(soup, "LabelseasonName"))
    announcements = _by_id_suffix(soup, "ContentPlaceHoldercontent_desc")

    containers = soup.select("div.weeksdata")
    in_weeks = sum(len(_cards(container)) for container in containers)
    if len(_cards(soup)) != in_weeks or text(
        _by_id_suffix(soup, "Labeltotalweeks")
    ) != str(len(containers)):
        raise LayoutChanged(PAGE)

    return CoursePage(
        course_id=course_id,
        season_id=season_id,
        code=code,
        name=name,
        season_title=season_title,
        announcements_html=announcements.decode_contents().strip(),
        weeks=tuple(_week(container) for container in containers),
    )


def _week(container: Tag) -> Week:
    header = container.find("div", class_="card-header")
    headings = header.find_all("h2") if isinstance(header, Tag) else []
    if len(headings) != 1:
        raise LayoutChanged(PAGE)
    heading = _WEEK_HEADING.match(text(headings[0]))
    if heading is None:
        raise LayoutChanged(PAGE)
    try:
        start = date(*(int(part) for part in heading.groups()))
    except ValueError:
        raise LayoutChanged(PAGE) from None
    return Week(
        start=start,
        announcement=_labelled_block(container, "Announcement"),
        description=_labelled_block(container, "Description"),
        items=tuple(_item(card) for card in _cards(container)),
    )


def _labelled_block(container: Tag, label: str) -> str:
    """The text of the `p` after the week's `<div><strong>{label}</strong></div>`."""
    labels = [
        strong
        for strong in container.find_all("strong")
        if text(strong) == label
        and strong.find_parent("div", class_="card-body") is None
    ]
    if len(labels) != 1 or not isinstance(labels[0].parent, Tag):
        raise LayoutChanged(PAGE)
    paragraph = labels[0].parent.find_next_sibling("p")
    if not isinstance(paragraph, Tag):
        raise LayoutChanged(PAGE)
    return _prose(paragraph)


def _item(card: Tag) -> ContentItem:
    card_id = _CARD_ID.match(str(card["id"]))
    if card_id is None:
        raise LayoutChanged(PAGE)
    content_id = integer(card_id[1], PAGE)
    headings = card.find_all("strong")
    if len(headings) != 1:
        raise LayoutChanged(PAGE)
    heading = _ITEM_HEADING.match(text(headings[0]))
    item_type = _ITEM_TYPE.match(
        " ".join(
            "".join(
                str(node) for node in card.contents if isinstance(node, NavigableString)
            ).split()
        )
    )
    if heading is None or item_type is None:
        raise LayoutChanged(PAGE)

    description = card.find_next_sibling("div")
    body = card.parent
    if not isinstance(description, Tag) or not isinstance(body, Tag):
        raise LayoutChanged(PAGE)
    download = _button(body, "a.contentbtn", content_id)
    video = _button(body, "input.vodbutton", content_id)

    links = [str(a["href"]).strip() for a in description.find_all("a", href=True)]
    href = str(download.get("href") or "").strip()
    video_url = None
    if not _hidden(video):
        video_url = str(video.get("data-url") or "").strip() or None
    file_url = None
    if href and video_url is None:
        if href.startswith(_UPLOADS):
            file_url = href
        else:
            links.append(href)

    return ContentItem(
        content_id=content_id,
        number=integer(heading["number"], PAGE),
        title=heading["title"],
        type=item_type["type"].strip(),
        description=_prose(description),
        file_url=file_url,
        video_url=video_url,
        links=tuple(dict.fromkeys(link for link in links if link)),
        seen=_SEEN.get(str(download.get("data-seen") or "").strip().casefold()),
    )


def _button(body: Tag, selector: str, content_id: int) -> Tag:
    """The card's one `selector` element, which must carry the card's content ID."""
    found = body.select(selector)
    if len(found) != 1 or found[0].get("data-contentid") != str(content_id):
        raise LayoutChanged(PAGE)
    return found[0]


def _prose(element: Tag) -> str:
    """Free text with whitespace collapsed, spaced at block elements but not inside inline ones.

    `text()` would put a space before the full stop in `<a>link</a>.`.
    """
    for block in element.find_all(_BLOCKS):
        block.insert_before(" ")
        block.insert_after(" ")
    return " ".join(element.get_text().split())


def _cards(root: Tag) -> list[Tag]:
    return root.find_all("div", id=_CARD_ID)


def _hidden(tag: Tag) -> bool:
    style = str(tag.get("style") or "")
    return "display:none" in "".join(style.split()).casefold()


def _by_id_suffix(soup: BeautifulSoup, suffix: str) -> Tag:
    """The one element whose ID ends with `suffix` (ASP.NET prefixes the IDs)."""
    found = soup.find_all(id=lambda value: bool(value) and value.endswith(suffix))
    if len(found) != 1:
        raise LayoutChanged(PAGE)
    return found[0]


def _hidden_id(soup: BeautifulSoup, suffix: str) -> int:
    field = _by_id_suffix(soup, suffix)
    if field.name != "input":
        raise LayoutChanged(PAGE)
    return integer(str(field.get("value") or ""), PAGE)
