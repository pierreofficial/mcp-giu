"""The HTML inside an element of an lxml tree, written the way BeautifulSoup writes it.

The course page parser reads the page with plain lxml, because building
BeautifulSoup's objects for a whole course page is slow. Its announcements block
still goes to code that expects BeautifulSoup's HTML, and lxml's own `tostring`
differs from it in whitespace, attribute order, quoting and entities. Writing the
block with lxml and parsing it again isn't safe either: HTML inside a badly nested
element can move when it is parsed a second time.

Two things lxml's tree doesn't keep: an attribute without a value (`nowrap`) gets
its name as its value, and a `<!DOCTYPE>` in the middle of a page is dropped.
Neither shows in the block's text.
"""

import re
from html import escape

from bs4.builder import HTMLTreeBuilder
from bs4.dammit import EntitySubstitution
from lxml import etree

_VOID = HTMLTreeBuilder.DEFAULT_EMPTY_ELEMENT_TAGS or frozenset[str]()
_LIST_ATTRIBUTES = HTMLTreeBuilder.DEFAULT_CDATA_LIST_ATTRIBUTES
"""By tag, or `*` for every tag: the attributes that hold a list, such as `class`."""
_KEEPS_WHITESPACE = HTMLTreeBuilder.DEFAULT_PRESERVE_WHITESPACE_TAGS
_NOT_ESCAPED = frozenset({"script", "style"})
_WHITESPACE = re.compile(r"[ \n\t\f\r]+")
_CHARSET = re.compile(r"((?:^|[\s;])charset=)[^;]*")


def inner_html(element: etree._Element) -> str:
    """`element`'s content as HTML: what BeautifulSoup's `decode_contents()` returns."""
    parts: list[str] = []
    preserved = sum(node.tag in _KEEPS_WHITESPACE for node in element.iterancestors())

    def add_text(text: str | None) -> None:
        if not text:
            return
        if not preserved and _WHITESPACE.fullmatch(text):
            text = "\n" if "\n" in text else " "
        parts.append(escape(text, quote=False))

    # Not recursive, so deep nesting can't reach Python's recursion limit.
    walk = etree.iterwalk(element, events=("start", "end", "comment", "pi"))
    for event, node in walk:
        if event == "start":
            preserved += node.tag in _KEEPS_WHITESPACE
            if node is not element:
                parts.append(_start_tag(node))
            if node.tag in _NOT_ESCAPED:
                parts.append(node.text or "")
            else:
                add_text(node.text)
            continue
        if event == "comment":
            parts.append(f"<!--{node.text or ' '}-->")
        elif event == "pi":
            parts.append(f"<?{node.target} {node.text or ''}>")
        else:
            preserved -= node.tag in _KEEPS_WHITESPACE
            if node is not element and not _is_void(node):
                parts.append(f"</{node.tag}>")
        if node is not element:
            add_text(node.tail)
    return "".join(parts)


def _is_void(node: etree._Element) -> bool:
    return node.tag in _VOID and not node.text and len(node) == 0


def _start_tag(node: etree._Element) -> str:
    attributes = dict(node.attrib)
    for name in _LIST_ATTRIBUTES["*"] | _LIST_ATTRIBUTES.get(node.tag, set()):
        if name in attributes:
            attributes[name] = " ".join(attributes[name].split())
    if node.tag == "meta":
        _declare_utf8(attributes)
    written = "".join(
        f" {name}={EntitySubstitution.quoted_attribute_value(escape(value, quote=False))}"
        for name, value in sorted(attributes.items())
    )
    return f"<{node.tag}{written}{'/' if _is_void(node) else ''}>"


def _declare_utf8(attributes: dict[str, str]) -> None:
    """Name UTF-8 in a `meta` tag that declares the encoding, as BeautifulSoup does."""
    if "charset" in attributes:
        attributes["charset"] = "utf-8"
    elif attributes.get("http-equiv", "").lower() == "content-type":
        content = attributes.get("content")
        if content is not None:
            attributes["content"] = _CHARSET.sub(r"\1utf-8", content)
