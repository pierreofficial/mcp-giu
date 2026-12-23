"""Jupyter notebooks: code, markdown and text outputs in cell order (T144).

A notebook is a JSON file. Each cell is written under a label (`[Cell 3, code]`), and
what a code cell printed follows under `[Output of cell 3]`. Pictures are stored in the
file as base64 text, which is never copied: an image output, or a picture inside a
markdown cell, leaves a short note instead. Progress bars and terminal colours are
reduced to the text they end with, and the outputs of one cell are cut in the middle,
with a note, past `MAX_OUTPUT_CHARS`. Code and markdown are never cut.

The text is split into pages of about `PAGE_CHARS` characters between cells; a longer
cell is split between lines. The split depends only on the file.
"""

import json
import re
from collections.abc import Iterator
from typing import Any

from bs4 import BeautifulSoup

from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError, Page
from giu_cms_mcp.extract.text import decode, split_text, trim

UNREADABLE = "The file is not a readable Jupyter notebook."
NOT_SHOWN = "[Image output, not shown]"

MAX_OUTPUT_CHARS = 6000
OUTPUT_TAIL_CHARS = 2000
# An HTML output past this is a widget's scripts and data, not text to read.
MAX_HTML_CHARS = 500_000

_BASE64 = "[A-Za-z0-9+/=]"
# Possessive (`++`, `*+`): otherwise the match remembers every character of a picture,
# which takes gigabytes of memory.
DATA_URI = re.compile(
    rf"data:[\w.+/-]*(?:;[\w=.-]+)*;base64,(?:{_BASE64}++|\n(?={_BASE64}{{20}}))*+"
)
ENCODED = re.compile(rf"(?<!{_BASE64}){_BASE64}{{1000,}}+")
# Half of a character written as two `\u` escapes. Postgres can't store it.
SURROGATES = re.compile("[\ud800-\udfff]+")
TERMINAL_CODE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
# `<Figure size 640x480 with 1 Axes>`, `<IPython.core.display.HTML object>`.
OBJECT_NAME = re.compile(r"<[^<>\n]*>")


def extract_notebook(data: bytes) -> list[Page]:
    try:
        notebook = json.loads(decode(data))
        cells = [
            text
            for number, cell in enumerate(notebook_cells(notebook), start=1)
            if (text := cell_text(number, cell))
        ]
    except (ValueError, TypeError, AttributeError, RecursionError):
        # Not JSON, or JSON of another shape.
        raise ExtractError(UNREADABLE) from None
    return [
        Page(page_no=number, text=text)
        for number, text in enumerate(split_cells(cells) or [""], start=1)
    ]


def notebook_cells(notebook: dict[str, Any]) -> list[dict[str, Any]]:
    if "cells" in notebook:
        return list(notebook["cells"])
    if "worksheets" in notebook:  # Before notebook format 4 (2014).
        return [
            cell for sheet in notebook["worksheets"] for cell in sheet.get("cells", ())
        ]
    raise ExtractError(UNREADABLE)


def cell_text(number: int, cell: dict[str, Any]) -> str:
    kind = cell.get("cell_type")
    kind = kind if kind in ("code", "markdown") else "text"
    parts = []
    source = without_images(joined(cell.get("source") or cell.get("input")))
    if source.strip():
        parts.append(f"[Cell {number}, {kind}]\n{trim(source)}")
    outputs = [trim(text) for text in output_texts(cell.get("outputs") or [])]
    output = shortened("\n".join(text for text in outputs if text))
    if output:
        parts.append(f"[Output of cell {number}]\n{output}")
    return "\n\n".join(parts)


def output_texts(outputs: list[dict[str, Any]]) -> Iterator[str]:
    for output in outputs:
        kind = output.get("output_type")
        if kind == "stream":
            yield printed(joined(output.get("text")))
        elif kind in ("error", "pyerr"):
            traceback = printed("\n".join(output.get("traceback") or ()))
            error = f"{output.get('ename', '')}: {output.get('evalue', '')}"
            yield traceback or printed(error)
        else:
            yield display_text(output.get("data") or old_display_data(output))


def old_display_data(output: dict[str, Any]) -> dict[str, Any]:
    names = {
        "text": "text/plain",
        "html": "text/html",
        "latex": "text/latex",
        "png": "image/png",
        "jpeg": "image/jpeg",
        "svg": "image/svg+xml",
    }
    return {names[key]: value for key, value in output.items() if key in names}


def display_text(data: dict[str, Any]) -> str:
    """The most readable form of one output, which a notebook stores in several."""
    for kind in ("text/markdown", "text/latex"):
        if text := printed(joined(data.get(kind))).strip():
            return text
    plain = printed(joined(data.get("text/plain")))
    if any(kind.startswith("image/") for kind in data):
        named = OBJECT_NAME.fullmatch(plain.strip())
        return NOT_SHOWN if named or not plain.strip() else f"{plain}\n{NOT_SHOWN}"
    if plain.strip() and not OBJECT_NAME.fullmatch(plain.strip()):
        return plain
    return html_text(joined(data.get("text/html"))) or plain


def html_text(html: str) -> str:
    if not html.strip():
        return ""
    if len(html) > MAX_HTML_CHARS:
        return "[Interactive output, not shown]"
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()
    for tag in soup.find_all(["td", "th"]):
        tag.append(" | ")
    for tag in soup.find_all(["br", "div", "li", "p", "tr"]):
        tag.append("\n")
    lines = (" ".join(line.split()) for line in soup.get_text().split("\n"))
    text = printed("\n".join(line for line in lines if line))
    return text or "[Interactive output, not shown]"


def joined(value: object) -> str:
    """A notebook's multi-line text: a string or a list of lines."""
    if isinstance(value, list):
        return "".join(line for line in value if isinstance(line, str))
    return value if isinstance(value, str) else ""


def printed(text: str) -> str:
    """Output as a terminal ends up showing it: a line rewritten with carriage returns
    (a progress bar) is its last version, and colours are dropped."""
    text = TERMINAL_CODE.sub("", text.replace("\r\n", "\n"))
    lines = (line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.split("\n"))
    return without_images("\n".join(lines))


def without_images(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = DATA_URI.sub("[embedded data, not shown]", text)
    text = ENCODED.sub("[encoded data, not shown]", text)
    text = SURROGATES.sub(whole_characters, text)
    return CONTROL.sub("", text)


def whole_characters(halves: re.Match[str]) -> str:
    """An emoji whose halves were in two pieces of the output; `\ufffd` for a half on
    its own."""
    return halves[0].encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def shortened(text: str) -> str:
    left_out = len(text) - MAX_OUTPUT_CHARS
    if left_out <= 0:
        return text
    head = text[: MAX_OUTPUT_CHARS - OUTPUT_TAIL_CHARS].rstrip()
    tail = text[-OUTPUT_TAIL_CHARS:].lstrip()
    note = f"[... {left_out:,} characters of this output left out ...]"
    return f"{head}\n{note}\n{tail}"


def split_cells(cells: list[str]) -> list[str]:
    pages: list[str] = []
    page = ""
    for cell in cells:
        if page and len(page) + 2 + len(cell) > PAGE_CHARS:
            pages.append(page)
            page = ""
        if len(cell) > PAGE_CHARS:
            pages += [part for part in map(trim, split_text(cell)) if part]
        else:
            page = f"{page}\n\n{cell}" if page else cell
    return [*pages, page] if page else pages
