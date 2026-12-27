"""Word text with python-docx (D07).

The body's headings, paragraphs and tables are read in document order: headings as
Markdown headings (`#` for the title and Heading 1, `##` for Heading 2, ...), tables
as Markdown tables, and empty paragraphs dropped. Text boxes follow the paragraph they
are attached to, equations are written as one line of text (`equations.py`), content
controls and tracked insertions are read as normal text, and a table inside a table
cell as lines of that cell (T144). Headers, footers, comments and deleted text are not
read.

A Word file has no fixed pages (they depend on the printer and fonts), so its text is
split into pages of about `PAGE_CHARS` characters between blocks: a paragraph or a
table is never split, and a heading stays on the page of the text that follows it. The
split depends only on the file, so page `n` is the same in `read_file`, search hits
and `view_page`.

Embedded pictures (in paragraphs and table cells) set `has_images` on their page.
They are not copied out at extraction time: like page images (D12), they are read on
demand from the kept original with `docx_page_images`, for `view_page`. The pictures
worth reading (`embedded.py`) are counted for the `ocr` job, which places their text
after the paragraph or table holding them (T074).
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from functools import partial
from io import BytesIO
from typing import Any
from zipfile import BadZipFile

import docx
from docx.document import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.parts.image import ImagePart
from docx.table import Table
from docx.text.paragraph import Paragraph

from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    ShownPicture,
    candidates,
    inline_image_text,
    is_large,
    log_unreadable,
    picture_pixels,
    pictures_to_read,
)
from giu_cms_mcp.extract.equations import MATH, equation_text
from giu_cms_mcp.extract.markdown import markdown_table, text_lines

UNREADABLE = "The file is not a readable Word file."

HEADING_STYLE = re.compile(r"Heading ([1-9])")
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
# Elements around normal content that python-docx skips together with that content:
# content controls, tracked insertions and moves, and older tags and fields.
WRAPPERS = tuple(
    qn(f"w:{name}")
    for name in ("sdt", "sdtContent", "ins", "moveTo", "smartTag", "fldSimple")
)
VML_IMAGEDATA = "{urn:schemas-microsoft-com:vml}imagedata"


@dataclass(frozen=True)
class EmbeddedImage:
    """A picture's bytes as stored in the file (`image/png`, `image/jpeg`, ...)."""

    content_type: str
    data: bytes


@dataclass(frozen=True)
class Block:
    """`images` holds each picture's size on paper, in square EMU (0 if not known), and
    `read` the ones OCR reads."""

    text: str
    heading: bool
    images: dict[ImagePart, int]
    read: tuple[ImagePart, ...] = ()


def extract_docx(data: bytes) -> list[Page]:
    pages = read_pages(data)
    log_unreadable(
        [
            "unknown format"
            for page in pages
            for block in page
            for part in block.images
            if pixel_size(part) is None
        ]
    )
    return [
        Page(
            page_no=number,
            text=page_text(page),
            has_images=any(block.images for block in page),
            large_images=sum(len(block.read) for block in page),
        )
        for number, page in enumerate(pages, start=1)
    ]


def page_text(page: list[Block], image_texts: Sequence[str | None] = ()) -> str:
    """The page's text; with `image_texts`, the text of each image OCR reads (in order,
    `None` when not read) after the block holding it."""
    texts = iter(image_texts)
    parts = []
    for block in page:
        parts.append(block.text)
        if image_texts:
            parts += [inline_image_text(next(texts, "")) for _ in block.read]
    return clean_text("\n\n".join(part for part in parts if part))


def pixel_size(part: ImagePart) -> tuple[int, int] | None:
    """`None` for a picture in an unknown format."""
    try:
        return part.image.px_width, part.image.px_height
    # The file's image parts are untrusted.
    except Exception:  # noqa: BLE001
        return None


def choose_pictures(pages: list[list[Block]], area: int) -> list[list[Block]]:
    """The pages with the pictures OCR reads in each block's `read`, each once. `area`
    is the size of the paper, in square EMU."""
    placed = [
        [(at, part) for at, block in enumerate(page) for part in block.images]
        for page in pages
    ]
    shown = []
    for page, pictures in zip(pages, placed, strict=True):
        found = []
        for index, (at, part) in enumerate(pictures):
            size = pixel_size(part)
            if size is None:
                continue
            share = page[at].images[part] / area if area else 0.0
            found.append(ShownPicture(index, part.sha1, is_large(*size), share))
        shown.append(candidates(found))
    chosen = []
    for page, pictures, indexes in zip(
        pages, placed, pictures_to_read(shown), strict=True
    ):
        read = [pictures[index] for index in indexes]
        chosen.append(
            [
                replace(block, read=tuple(part for in_, part in read if in_ == at))
                for at, block in enumerate(page)
            ]
        )
    return chosen


def docx_page_pictures(pages: list[list[Block]], page_no: int) -> list[EmbeddedPicture]:
    """The pictures OCR reads on page `page_no` of `read_pages`, as `page_text` places
    them."""
    return [
        EmbeddedPicture(part.partname, partial(picture_pixels, part.blob))
        for block in pages[page_no - 1]
        for part in block.read
    ]


def docx_page_images(data: bytes, page_no: int) -> list[EmbeddedImage]:
    """The pictures on page `page_no` (as numbered by `extract_docx`) in document
    order, each once. Raises `ExtractError` for an unreadable file or a page past the
    end."""
    pages = read_pages(data)
    if not 1 <= page_no <= len(pages):
        raise ExtractError("The Word file has no such page.")
    return page_images(pages[page_no - 1])


def page_images(page: list[Block]) -> list[EmbeddedImage]:
    images = dict.fromkeys(part for block in page for part in block.images)
    return [EmbeddedImage(part.content_type, part.blob) for part in images]


def read_pages(data: bytes) -> list[list[Block]]:
    """The body's blocks split into pages, with the pictures OCR reads chosen; always at
    least one page."""
    try:
        document = docx.Document(BytesIO(data))
        simplify(document.element.body)
        blocks = list(read_blocks(document))
        paper = page_area(document)
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError, SyntaxError):
        # Not a ZIP, a ZIP without a Word document (python-docx raises ValueError for
        # another Office file), or damaged parts (lxml's XML errors are SyntaxErrors).
        # Password-protected and old binary .doc files are not ZIPs either.
        raise ExtractError(UNREADABLE) from None
    return choose_pictures(split_pages(blocks), paper)


def page_area(document: Document) -> int:
    """The first section's paper size in square EMU, 0 if the file doesn't say."""
    for section in document.sections:
        return (section.page_width or 0) * (section.page_height or 0)
    return 0


def simplify(body: Any) -> None:
    """Change the parsed body, in memory, so that python-docx sees all its text and
    nothing deleted."""
    for deleted in list(body.iter(qn("w:del"), qn("w:moveFrom"))):
        deleted.getparent().remove(deleted)
    for choice in list(body.iter(MC + "Choice")):
        # `Fallback` repeats the text box for older programs.
        if next(choice.iter(qn("w:txbxContent")), None) is not None:
            for fallback in choice.itersiblings(MC + "Fallback"):
                fallback.getparent().remove(fallback)
    for tag in (MATH + "oMathPara", MATH + "oMath"):
        for equation in list(body.iter(tag)):
            run: Any = OxmlElement("w:r")
            run.text = equation_text(equation)
            equation.addprevious(run)
            equation.getparent().remove(equation)
    for wrapper in list(body.iter(*WRAPPERS)):
        for child in list(wrapper):
            wrapper.addprevious(child)
        wrapper.getparent().remove(wrapper)


def read_blocks(document: Document) -> Iterator[Block]:
    for item in document.iter_inner_content():
        images = embedded_images(document, item._element)
        if isinstance(item, Paragraph):
            text, heading = paragraph_text(item)
        else:
            text, heading = table_text(item), False
        if text or images:
            yield Block(text, heading, images)
        if isinstance(item, Paragraph) and (boxes := text_boxes(item._p)):
            yield Block(boxes, False, {})


def paragraph_text(paragraph: Paragraph) -> tuple[str, bool]:
    text = text_lines(paragraph.text)
    level = heading_level(paragraph)
    if level and text:
        return "#" * level + " " + " ".join(text.splitlines()), True
    return text, False


def heading_level(paragraph: Paragraph) -> int:
    """1-6 for the Title and Heading styles, 0 otherwise. Word stores built-in style
    names in English whatever the user's language."""
    name = paragraph.style.name if paragraph.style is not None else None
    if name == "Title":
        return 1
    match = HEADING_STYLE.fullmatch(name or "")
    return min(int(match.group(1)), 6) if match else 0


def table_text(table: Table) -> str:
    # A merged cell is repeated in each row and column it spans, which keeps the
    # Markdown columns aligned.
    return markdown_table(
        [[story_text(cell._tc) for cell in row.cells] for row in table.rows]
    )


def story_text(container: Any) -> str:
    """The paragraphs and tables of a table cell or text box, as lines."""
    lines = []
    for child in container.iterchildren(qn("w:p"), qn("w:tbl")):
        if child.tag == qn("w:p"):
            lines += [child.text, text_boxes(child)]
        else:
            lines += [
                ", ".join(filter(None, map(story_text, row.iterchildren(qn("w:tc")))))
                for row in child.iterchildren(qn("w:tr"))
            ]
    return text_lines("\n".join(lines))


def text_boxes(paragraph: Any) -> str:
    # A box inside a box belongs to a paragraph of the outer one, which reads it.
    boxes = (
        box
        for box in paragraph.iter(qn("w:txbxContent"))
        if next(box.iterancestors(qn("w:p"))) is paragraph
    )
    return "\n".join(filter(None, map(story_text, boxes)))


def embedded_images(
    document: Document, element: BaseOxmlElement
) -> dict[ImagePart, int]:
    """Pictures embedded in `element`, each once with its size on paper: DrawingML
    pictures and older VML ones (size not read). Linked (not embedded) pictures and
    broken references are skipped."""
    references = [
        (blip.get(qn("r:embed")), drawn_area(blip))
        for blip in element.iter(qn("a:blip"))
    ]
    references += [(data.get(qn("r:id")), 0) for data in element.iter(VML_IMAGEDATA)]
    related = document.part.related_parts
    images: dict[ImagePart, int] = {}
    for reference, area in references:
        part = related.get(reference) if reference is not None else None
        if isinstance(part, ImagePart):
            images[part] = max(images.get(part, 0), area)
    return images


def drawn_area(blip: Any) -> int:
    """From the picture's own size: the drawing's is the whole group's for a picture in
    a group."""
    for size in blip.xpath("../../pic:spPr/a:xfrm/a:ext"):
        return int(size.get("cx", 0)) * int(size.get("cy", 0))
    return 0


def split_pages(blocks: list[Block]) -> list[list[Block]]:
    pages: list[list[Block]] = []
    page: list[Block] = []
    size = 0
    for block in blocks:
        # A picture with no text stays on the current page.
        if page and block.text and size + len(block.text) > PAGE_CHARS:
            # Headings at the end of a full page move to the next page with their text.
            carried: list[Block] = []
            while len(page) > 1 and page[-1].heading:
                carried.insert(0, page.pop())
            pages.append(page)
            page = carried
            size = sum(len(carried_block.text) + 2 for carried_block in carried)
        page.append(block)
        size += len(block.text) + 2
    pages.append(page)
    return pages
