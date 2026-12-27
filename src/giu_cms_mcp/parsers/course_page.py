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

This parser reads lxml's tree directly, unlike the others, which use
BeautifulSoup. A course page is the largest page the server reads, about 200 KB,
and building BeautifulSoup's objects for it stopped the web server for 0.3 to
0.8 seconds (T156).
"""

import re
from dataclasses import dataclass
from datetime import date

from lxml import etree

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import course_label, integer
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.inner_html import inner_html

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
_BLOCKS = frozenset({
    "br", "div", "p", "li", "ul", "ol", "table", "tr", "td", "th", "hr", "pre", "blockquote",
    "h1", "h2", "h3", "h4", "h5", "h6",
})  # fmt: skip
# Elements are looked up by tag with XPath only: after some malformed HTML, lxml's
# `iter("div")` and the like silently miss most of the `div`s in the tree.
_WITH_ID = etree.XPath("descendant-or-self::*[@id]")
_DESCENDANTS = {
    tag: etree.XPath(f"descendant::{tag}")
    for tag in ("a", "div", "h2", "input", "strong")
}
_PARENT_DIVS = etree.XPath("ancestor::div")
_NEXT_DIV = etree.XPath("following-sibling::div[1]")
_NEXT_P = etree.XPath("following-sibling::p[1]")
# Elements whose text isn't part of the page's text.
_UNREAD = etree.XPath(
    "|".join(
        f"descendant::{tag}" for tag in ("script", "style", "template", "rt", "rp")
    )
)
# Leaves out comments, unlike `itertext()`.
_TEXTS = etree.XPath("descendant::text()", smart_strings=False)
_OWN_TEXTS = etree.XPath("child::text()", smart_strings=False)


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
    root = _tree(html)
    by_id = [(element.get("id"), element) for element in _WITH_ID(root)]

    course_id = _hidden_id(by_id, "HiddenFieldcourseid")
    season_id = _hidden_id(by_id, "HiddenFieldseasonid")
    announcements = _by_id_suffix(by_id, "ContentPlaceHoldercontent_desc")
    announcements_html = inner_html(announcements).strip()
    # After the announcements, which are returned with these texts in them.
    _remove_unread_text(root)

    code, name, label_id = course_label(
        _text(_by_id_suffix(by_id, "LabelCourseName")), PAGE
    )
    if label_id != course_id:
        raise LayoutChanged(PAGE)
    season_title = _text(_by_id_suffix(by_id, "LabelseasonName"))

    containers = _with_class(root, "div", "weeksdata")
    in_weeks = sum(len(_cards(container)) for container in containers)
    if len(_cards(root)) != in_weeks or _text(
        _by_id_suffix(by_id, "Labeltotalweeks")
    ) != str(len(containers)):
        raise LayoutChanged(PAGE)

    return CoursePage(
        course_id=course_id,
        season_id=season_id,
        code=code,
        name=name,
        season_title=season_title,
        announcements_html=announcements_html,
        weeks=tuple(_week(container) for container in containers),
    )


def _tree(html: str) -> etree._Element:
    # Without `huge_tree`, elements nested deeper than 256 levels end the page.
    parser = etree.HTMLParser(huge_tree=True)
    try:
        # `feed`, as BeautifulSoup does: other entry points can build another tree.
        parser.feed(html.removeprefix("\ufeff"))
        root = parser.close()
    except etree.XMLSyntaxError:  # an empty page
        raise LayoutChanged(PAGE) from None
    if root is None:  # nothing but whitespace or comments
        raise LayoutChanged(PAGE)
    if parser.feed_error_log.filter_from_fatals():
        # libxml2 stopped before the end, at 2,048 levels: never return part of a page.
        raise LayoutChanged(PAGE)
    # What follows a stray `</html>`, for example in a pasted email, is in another
    # top-level element (libxml2 2.14).
    for rest in list(root.itersiblings()):
        root.append(rest)
    return root


def _week(container: etree._Element) -> Week:
    headers = _with_class(container, "div", "card-header")
    headings = _DESCENDANTS["h2"](headers[0]) if headers else []
    if len(headings) != 1:
        raise LayoutChanged(PAGE)
    heading = _WEEK_HEADING.match(_text(headings[0]))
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


def _labelled_block(container: etree._Element, label: str) -> str:
    """The text of the `p` after the week's `<div><strong>{label}</strong></div>`."""
    labels = [
        strong
        for strong in _DESCENDANTS["strong"](container)
        if _text(strong) == label
        and not any(_has_class(div, "card-body") for div in _PARENT_DIVS(strong))
    ]
    if len(labels) != 1:
        raise LayoutChanged(PAGE)
    paragraphs = _NEXT_P(labels[0].getparent())
    if not paragraphs:
        raise LayoutChanged(PAGE)
    return _prose(paragraphs[0])


def _item(card: etree._Element) -> ContentItem:
    card_id = _CARD_ID.match(card.get("id"))
    if card_id is None:
        raise LayoutChanged(PAGE)
    content_id = integer(card_id[1], PAGE)
    headings = _DESCENDANTS["strong"](card)
    if len(headings) != 1:
        raise LayoutChanged(PAGE)
    heading = _ITEM_HEADING.match(_text(headings[0]))
    item_type = _ITEM_TYPE.match(" ".join("".join(_OWN_TEXTS(card)).split()))
    if heading is None or item_type is None:
        raise LayoutChanged(PAGE)

    descriptions = _NEXT_DIV(card)
    if not descriptions:
        raise LayoutChanged(PAGE)
    description = descriptions[0]
    body = card.getparent()
    download = _button(body, "a", "contentbtn", content_id)
    video = _button(body, "input", "vodbutton", content_id)

    links = [a.get("href", "").strip() for a in _DESCENDANTS["a"](description)]
    href = download.get("href", "").strip()
    video_url = None
    if not _hidden(video):
        video_url = video.get("data-url", "").strip() or None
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
        seen=_SEEN.get(download.get("data-seen", "").strip().casefold()),
    )


def _button(
    body: etree._Element, tag: str, class_name: str, content_id: int
) -> etree._Element:
    """The card's one `tag.class_name`, which must carry the card's content ID."""
    found = _with_class(body, tag, class_name)
    if len(found) != 1 or found[0].get("data-contentid") != str(content_id):
        raise LayoutChanged(PAGE)
    return found[0]


def _text(element: etree._Element) -> str:
    """The element's text with whitespace collapsed to single spaces."""
    return " ".join(" ".join(_TEXTS(element)).split())


def _prose(element: etree._Element) -> str:
    """Free text with whitespace collapsed, spaced at block elements but not inside inline ones.

    `_text()` would put a space before the full stop in `<a>link</a>.`.
    """
    parts: list[str] = []
    # Not recursive, so deep nesting can't reach Python's recursion limit.
    walk = etree.iterwalk(element, events=("start", "end", "comment", "pi"))
    for event, node in walk:
        if node.tag in _BLOCKS:
            parts.append(" ")
        if event == "start":
            parts.append(node.text or "")
        elif node is not element:
            parts.append(node.tail or "")
    return " ".join("".join(parts).split())


def _remove_unread_text(root: etree._Element) -> None:
    for element in _UNREAD(root):
        for node in element.iter():
            node.text = None
            if node is not element:
                node.tail = None


def _cards(root: etree._Element) -> list[etree._Element]:
    return [
        div for div in _DESCENDANTS["div"](root) if _CARD_ID.match(div.get("id", ""))
    ]


def _with_class(
    root: etree._Element, tag: str, class_name: str
) -> list[etree._Element]:
    return [
        element
        for element in _DESCENDANTS[tag](root)
        if _has_class(element, class_name)
    ]


def _has_class(element: etree._Element, class_name: str) -> bool:
    return class_name in element.get("class", "").split()


def _hidden(element: etree._Element) -> bool:
    return "display:none" in "".join(element.get("style", "").split()).casefold()


def _by_id_suffix(
    by_id: list[tuple[str, etree._Element]], suffix: str
) -> etree._Element:
    """The one element whose ID ends with `suffix` (ASP.NET prefixes the IDs)."""
    found = [element for value, element in by_id if value.endswith(suffix)]
    if len(found) != 1:
        raise LayoutChanged(PAGE)
    return found[0]


def _hidden_id(by_id: list[tuple[str, etree._Element]], suffix: str) -> int:
    field = _by_id_suffix(by_id, suffix)
    if field.tag != "input":
        raise LayoutChanged(PAGE)
    return integer(field.get("value", ""), PAGE)
