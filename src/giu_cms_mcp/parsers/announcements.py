"""Convert a course's announcements block to Markdown, as-is.

The input is `CoursePage.announcements_html`: the inner HTML of the rich-text
block staff edit at the top of a course page
(docs/engineering/cms-reference.md#course-page-courseviewstnaspx). Headings,
paragraphs, line breaks, lists, links, emphasis and tables are kept in the
CMS's order; nothing is summarised or reordered
(docs/prd/P03-announcements-notifications.md R1).

The block is untrusted. No HTML reaches the output: scripts, styles, forms and
embeds are dropped, and text is escaped with `escape_markdown`, plus the
characters that would start a heading, quote or list at the start of a line.
Links keep only `http`, `https`, `mailto` and `tel` targets, made absolute
against the course page; any other link keeps just its text.
"""

import re
from collections.abc import Iterable
from itertools import pairwise
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString, PageElement, PreformattedString

from giu_cms_mcp.cms.client import CMS_BASE_URL
from giu_cms_mcp.markdown import Markdown, code, escape_markdown, heading
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH

NO_ANNOUNCEMENTS = Markdown("_No announcements._")
"""What an empty announcements block (nothing visible in it) converts to."""

# Relative links in the block are relative to the course page.
_BASE_URL = CMS_BASE_URL + COURSE_PAGE_PATH
_LINK_SCHEMES = frozenset({"http", "https", "mailto", "tel"})
_WEB_SCHEMES = frozenset({"http", "https"})
# Characters left as they are in a link target; the rest is percent-encoded, so
# a target never holds a space, `(`, `)`, `<`, `>`, `\` or `|`.
_URL_SAFE = "!#$%&'*+,/:;=?@[]~"

_DROP = [
    "script", "style", "noscript", "template", "head", "title", "meta", "link", "base",
    "object", "embed", "applet", "svg", "math", "canvas", "audio", "video", "source",
    "track", "map", "input", "select", "textarea", "button", "frame", "frameset",
]  # fmt: skip
_BLOCKS = frozenset({
    "address", "article", "aside", "blockquote", "caption", "center", "dd", "details",
    "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form",
    "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "iframe", "li", "main", "nav",
    "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th",
    "thead", "tr", "ul",
})  # fmt: skip
_HEADINGS = {f"h{level}": level for level in range(1, 7)}
_CODE = frozenset({"code", "kbd", "samp", "tt"})
_BOLD = frozenset({"b", "strong"})
_ITALIC = frozenset({"em", "i", "cite", "dfn", "var"})
_STRIKE = frozenset({"s", "strike", "del"})
_LINK = "link"
"""In `active`: inside a link, where another link or an image can't go."""

_BOLD_WEIGHT = re.compile(r"font-weight:(bold|bolder|[6-9]00)\b")
_NORMAL_WEIGHT = re.compile(r"font-weight:(normal|lighter|[1-5]00)\b")
_ITALIC_STYLE = re.compile(r"font-style:(italic|oblique)\b")
_NORMAL_STYLE = re.compile(r"font-style:normal\b")
_LINE_THROUGH = re.compile(r"text-decoration(-line)?:[^;]*line-through")
# A line that Markdown would read as a list item, a setext underline or a rule.
_LIST_MARK = re.compile(r"^[-+](?= |$)")
_ORDERED_MARK = re.compile(r"^[0-9]{1,9}(?=[.)](?: |$))")
_UNDERLINE = re.compile(r"^[-=][-= ]*$")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_EDGE_CONTROLS = re.compile(r"^[\x00-\x20\x7f]+|[\x00-\x20\x7f]+$")
_BLOCK_NAMES = sorted(_BLOCKS)
_LIST_START = re.compile(r"- |\d+\. ")


def link_url(href: str) -> str | None:
    """A link from a course page as an absolute, percent-encoded target, or None.

    Only `http`, `https`, `mailto` and `tel` are kept, and a relative link is
    made absolute against the course page, as in the announcements block. The
    result holds no space, `<` or `>`, so it is safe as an autolink `<…>`.
    """
    return _url(href, _LINK_SCHEMES)


def announcements_markdown(html: str, min_level: int = 1) -> Markdown:
    """The announcements block as Markdown, or `NO_ANNOUNCEMENTS` when it shows nothing.

    `min_level` is the highest heading level the block may use, so it fits
    under the heading a tool puts above it. When the block's highest heading
    is above it, every heading moves down by the same number of levels, down
    to level 6 at most: with `min_level=4`, `<h2>` and `<h3>` become `####`
    and `#####`.
    """
    if not 1 <= min_level <= 6:
        raise ValueError(f"min_level must be 1 to 6, not {min_level}")
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(_DROP):
        tag.decompose()
    _shift_headings(soup, min_level)
    root = soup.body if soup.body is not None else soup
    markdown = "\n\n".join(_blocks(root))
    return Markdown(markdown) if markdown else NO_ANNOUNCEMENTS


def history_markdown(announcements_html: str) -> str:
    """The announcements block as stored in the history (T045): Markdown with
    headings from level 1, or empty when the block shows nothing. The tools and
    the notifier (T119) both store it, so their versions compare."""
    markdown = announcements_markdown(announcements_html)
    return "" if markdown == NO_ANNOUNCEMENTS else markdown


def _shift_headings(soup: BeautifulSoup, min_level: int) -> None:
    headings = soup.find_all(list(_HEADINGS))
    if not headings:
        return
    shift = max(0, min_level - min(_HEADINGS[tag.name] for tag in headings))
    for tag in headings:
        tag.name = f"h{min(_HEADINGS[tag.name] + shift, 6)}"


# Blocks ----------------------------------------------------------------------


def _blocks(node: Tag, wrap: tuple[str, ...] = ()) -> list[str]:
    """`node`'s children as Markdown blocks. Runs of inline content become paragraphs.

    `wrap` holds the emphasis markers of inline elements (such as `<b>`) that
    contain blocks; each paragraph line is wrapped in them.
    """
    blocks: list[str] = []
    run: list[PageElement] = []
    for child in node.children:
        if isinstance(child, Tag) and _is_block(child):
            blocks.extend(_paragraphs(run, wrap))
            run = []
            blocks.extend(_block(child, wrap))
        else:
            run.append(child)
    blocks.extend(_paragraphs(run, wrap))
    return [block for block in blocks if block]


def _is_block(tag: Tag) -> bool:
    if tag.name in _BLOCKS:
        return True
    # An inline element wrapping blocks (`<font><table>…`) is rendered as blocks,
    # so its tables and lists survive. Links stay inline to keep their target.
    return tag.name != "a" and tag.find(_BLOCK_NAMES) is not None


def _block(tag: Tag, wrap: tuple[str, ...]) -> list[str]:
    name = tag.name
    if name in _HEADINGS:
        text = _one_line(_inline_all(tag.children, frozenset()))
        return [heading(Markdown(text), _HEADINGS[name])] if text else []
    if name in ("ul", "ol"):
        return [_list(tag)]
    if name == "table":
        return _table(tag)
    if name == "pre":
        return [_pre(tag)]
    if name == "blockquote":
        inner = "\n\n".join(_blocks(tag, wrap))
        return ["\n".join(f"> {line}" if line else ">" for line in inner.split("\n"))]
    if name == "hr":
        return ["---"]
    if name == "iframe":
        url = _url(tag.get("src"), _WEB_SCHEMES)
        return [f"<{url}>"] if url else []
    markers = tuple(m for m in _markers(tag) if m not in wrap)
    return _blocks(tag, wrap + markers)


def _paragraphs(run: list[PageElement], wrap: tuple[str, ...]) -> list[str]:
    """Inline content as paragraphs: one line break is a hard break, two start a new paragraph."""
    text = _inline_all(run, frozenset(wrap))
    paragraphs: list[list[str]] = [[]]
    for raw in text.split("\n"):
        line = _spaces(raw)
        if not line:
            if paragraphs[-1]:
                paragraphs.append([])
            continue
        line = _escape_line_start(line)
        for marker in reversed(wrap):
            line = _wrap(line, marker)
        paragraphs[-1].append(line)
    # A backslash at the end of a line is a hard line break.
    return ["\\\n".join(lines) for lines in paragraphs if lines]


def _escape_line_start(line: str) -> str:
    """Escape what would make a line a heading, a quote, a list item or a rule.

    Everything else that is special is escaped inside the text already.
    """
    if line[0] in "#>" or _LIST_MARK.match(line) or _UNDERLINE.match(line):
        return "\\" + line
    number = _ORDERED_MARK.match(line)
    if number:
        return line[: number.end()] + "\\" + line[number.end() :]
    return line


def _list(tag: Tag) -> str:
    ordered = tag.name == "ol"
    start = _number(tag.get("start"), default=1) if ordered else 1
    items: list[list[str]] = []
    for child in tag.children:
        if isinstance(child, Tag) and child.name == "li":
            items.append(_blocks(child))
        elif isinstance(child, Tag) and child.name in ("ul", "ol") and items:
            # A list nested directly in a list belongs to the item before it.
            items[-1].append(_list(child))
        elif isinstance(child, Tag) and _is_block(child):
            items.append(_block(child, ()))
        else:
            items.append(_paragraphs([child], ()))
    lines: list[str] = []
    for number, blocks in enumerate((b for b in items if b), start=start):
        marker = f"{number}." if ordered else "-"
        content = blocks[0]
        for previous, block in pairwise(blocks):
            # Paragraph text never starts with `- ` or `N. ` (it is escaped), so
            # these are nested lists, which may follow a paragraph line directly.
            tight = bool(_LIST_START.match(block)) and not previous.startswith("|")
            content += ("\n" if tight else "\n\n") + block
        indent = " " * (len(marker) + 1)
        for index, line in enumerate(content.split("\n")):
            if index == 0:
                lines.append(f"{marker} {line}")
            else:
                lines.append(f"{indent}{line}" if line else "")
    return "\n".join(lines)


def _table(tag: Tag) -> list[str]:
    """A table as a Markdown table; its first row is the header row.

    A cell spanning rows is repeated in each row, so every row reads on its
    own; a cell spanning columns fills the first and leaves the rest empty. A
    table of one cell (layout) is rendered as its content.
    """
    rows = [row for row in tag.find_all("tr") if row.find_parent("table") is tag]
    cells = [
        [cell for cell in row.find_all(["td", "th"], recursive=False)] for row in rows
    ]
    caption = tag.find("caption")
    before = (
        _paragraphs([caption], ())
        if isinstance(caption, Tag) and caption.find_parent("table") is tag
        else []
    )
    if sum(len(row) for row in cells) == 1:
        return before + _blocks(next(cell for row in cells for cell in row))

    grid: list[list[str]] = []
    # Column -> (value, rows still to fill) for cells spanning rows.
    pending: dict[int, tuple[str, int]] = {}
    for row_cells in cells:
        row: list[str] = []
        for cell in row_cells:
            _carry(row, pending)
            value = _cell(cell)
            span = min(_number(cell.get("rowspan"), default=1), 100)
            for column in range(min(_number(cell.get("colspan"), default=1), 50)):
                if span > 1:
                    pending[len(row)] = (value if column == 0 else "", span - 1)
                row.append(value if column == 0 else "")
        _carry(row, pending)
        for column in sorted(c for c in pending if c >= len(row)):
            row.extend([""] * (column - len(row)))
            _carry(row, pending)
        grid.append(row)

    grid = [row for row in grid if any(row)]
    if not grid:
        return before
    width = max(len(row) for row in grid)
    lines = [_table_row(row + [""] * (width - len(row))) for row in grid]
    lines.insert(1, "|" + "---|" * width)
    return [*before, "\n".join(lines)]


def _carry(row: list[str], pending: dict[int, tuple[str, int]]) -> None:
    """Fill the row's next columns from cells above that span into it."""
    while len(row) in pending:
        value, left = pending.pop(len(row))
        if left > 1:
            pending[len(row)] = (value, left - 1)
        row.append(value)


def _cell(cell: Tag) -> str:
    """A table cell on one line; its lines (from `<br>`, paragraphs, items) joined by `; `."""
    lines = (
        _spaces(line) for line in _inline_all(cell.children, frozenset()).split("\n")
    )
    return "; ".join(line for line in lines if line)


def _table_row(cells: list[str]) -> str:
    # A pipe ends the cell, even inside a code span, unless escaped.
    return "| " + " | ".join(_UNESCAPED_PIPE.sub(r"\\|", c) for c in cells) + " |"


def _pre(tag: Tag) -> str:
    """Preformatted text as a fenced code block, longer-fenced than any backtick run in it."""
    text = tag.get_text().strip("\n").rstrip()
    if not text.strip():
        return ""
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", text))])
    return f"{fence}\n{text}\n{fence}"


# Inline ----------------------------------------------------------------------


def _inline_all(nodes: Iterable[PageElement], active: frozenset[str]) -> str:
    return "".join(_inline(node, active) for node in nodes)


def _inline(node: PageElement, active: frozenset[str]) -> str:
    """Inline Markdown, with `\\n` for each line break; blocks inside become separate lines.

    `active` holds the emphasis markers already applied, and `_LINK` inside a link.
    """
    if isinstance(node, PreformattedString):  # comments, CDATA, declarations
        return ""
    if isinstance(node, NavigableString):
        return _text(str(node))
    if not isinstance(node, Tag):
        return ""
    name = node.name
    if name == "br":
        return "\n"
    if name == "img":
        return _image(node, active)
    if name == "a":
        return _link(node, active)
    if name in _CODE:
        text = " ".join(node.get_text().split())
        return code(text) if text else ""
    if name == "iframe":
        url = _url(node.get("src"), _WEB_SCHEMES)
        return f"\n<{url}>\n" if url and _LINK not in active else ""
    markers = _markers(node)
    inner = _inline_all(node.children, active | set(markers))
    for marker in markers:
        if marker not in active:
            inner = _wrap(inner, marker)
    return f"\n{inner}\n" if name in _BLOCKS else inner


def _text(text: str) -> str:
    """A text node, escaped, with its whitespace collapsed but kept at its edges."""
    collapsed = re.sub(r"\s+", " ", text)
    if not collapsed.strip():
        return collapsed
    lead = " " if collapsed.startswith(" ") else ""
    trail = " " if collapsed.endswith(" ") else ""
    return f"{lead}{escape_markdown(collapsed)}{trail}"


def _link(tag: Tag, active: frozenset[str]) -> str:
    inner = _inline_all(tag.children, active | {_LINK})
    if _LINK in active:
        return inner
    url = _url(tag.get("href"), _LINK_SCHEMES)
    if url is None:
        return inner
    text = _spaces(inner.replace("\n", " "))
    if not text:
        return f"<{url}>"
    lead = " " if inner[:1].isspace() else ""
    trail = " " if inner[-1:].isspace() else ""
    return f"{lead}[{text}]({url}){trail}"


def _image(tag: Tag, active: frozenset[str]) -> str:
    alt = _spaces(_text(str(tag.get("alt") or "")))
    url = None if _LINK in active else _url(tag.get("src"), _WEB_SCHEMES)
    return f"![{alt}]({url})" if url else alt


def _markers(tag: Tag) -> tuple[str, ...]:
    """The Markdown emphasis an element shows, from its tag or its inline style."""
    style = "".join(str(tag.get("style") or "").split()).casefold()
    name = tag.name
    markers = []
    if (name in _BOLD and not _NORMAL_WEIGHT.search(style)) or _BOLD_WEIGHT.search(
        style
    ):
        markers.append("**")
    if (name in _ITALIC and not _NORMAL_STYLE.search(style)) or _ITALIC_STYLE.search(
        style
    ):
        markers.append("*")
    if name in _STRIKE or _LINE_THROUGH.search(style):
        markers.append("~~")
    return tuple(markers)


def _wrap(text: str, marker: str) -> str:
    """Wrap each line of `text` in `marker`, outside the line's edge spaces."""
    lines = []
    for line in text.split("\n"):
        core = line.strip(" ")
        if core:
            lead = " " if line.startswith(" ") else ""
            trail = " " if line.endswith(" ") else ""
            line = f"{lead}{marker}{core}{marker}{trail}"
        lines.append(line)
    return "\n".join(lines)


# Values ----------------------------------------------------------------------


def _url(value: object, schemes: frozenset[str]) -> str | None:
    """An absolute, percent-encoded link target, or None for a target that isn't allowed."""
    if not isinstance(value, str):
        return None
    # Browsers ignore edge whitespace and control characters, and tabs and
    # line breaks anywhere: `java\tscript:` is `javascript:`.
    href = _EDGE_CONTROLS.sub("", re.sub(r"[\t\n\r]", "", value))
    if not href or href.startswith("#"):
        return None
    url = urljoin(_BASE_URL, href)
    parts = urlsplit(url)
    if parts.scheme not in schemes or (
        parts.scheme in _WEB_SCHEMES and not parts.netloc
    ):
        return None
    return quote(url, safe=_URL_SAFE)


def _number(value: object, *, default: int) -> int:
    match = re.match(r"\s*([0-9]{1,4})", value) if isinstance(value, str) else None
    return int(match[1]) if match and int(match[1]) > 0 else default


def _spaces(text: str) -> str:
    return re.sub(" {2,}", " ", text).strip(" ")


def _one_line(text: str) -> str:
    return _spaces(text.replace("\n", " "))
