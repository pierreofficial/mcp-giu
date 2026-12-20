"""Word text with python-docx (D07).

The body's headings, paragraphs and tables are read in document order: headings as
Markdown headings (`#` for the title and Heading 1, `##` for Heading 2, ...), tables
as Markdown tables, and empty paragraphs dropped. Headers, footers, text boxes and
comments are not read.

A Word file has no fixed pages (they depend on the printer and fonts), so its text is
split into pages of about `PAGE_CHARS` characters between blocks: a paragraph or a
table is never split, and a heading stays on the page of the text that follows it. The
split depends only on the file, so page `n` is the same in `read_file`, search hits
and `view_page`.

Embedded pictures (in paragraphs and table cells) set `has_images` on their page.
They are not copied out at extraction time: like page images (D12), they are read on
demand from the kept original with `docx_page_images`, for `view_page`.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile

import docx
from docx.document import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.parts.image import ImagePart
from docx.table import Table
from docx.text.paragraph import Paragraph

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.markdown import markdown_table, text_lines

# About one printed page of text.
PAGE_CHARS = 3000

UNREADABLE = "The file is not a readable Word file."

HEADING_STYLE = re.compile(r"Heading ([1-9])")
VML_IMAGEDATA = "{urn:schemas-microsoft-com:vml}imagedata"


@dataclass(frozen=True)
class EmbeddedImage:
    """A picture's bytes as stored in the file (`image/png`, `image/jpeg`, ...)."""

    content_type: str
    data: bytes


@dataclass(frozen=True)
class Block:
    text: str
    heading: bool
    images: tuple[ImagePart, ...]


def extract_docx(data: bytes) -> list[Page]:
    return [
        Page(
            page_no=number,
            text=clean_text("\n\n".join(block.text for block in page if block.text)),
            has_images=any(block.images for block in page),
        )
        for number, page in enumerate(read_pages(data), start=1)
    ]


def docx_page_images(data: bytes, page_no: int) -> list[EmbeddedImage]:
    """The pictures on page `page_no` (as numbered by `extract_docx`) in document
    order, each once. Raises `ExtractError` for an unreadable file or a page past the
    end."""
    pages = read_pages(data)
    if not 1 <= page_no <= len(pages):
        raise ExtractError("The Word file has no such page.")
    images = dict.fromkeys(
        part for block in pages[page_no - 1] for part in block.images
    )
    return [EmbeddedImage(part.content_type, part.blob) for part in images]


def read_pages(data: bytes) -> list[list[Block]]:
    """The body's blocks split into pages; always at least one page."""
    try:
        document = docx.Document(BytesIO(data))
        blocks = list(read_blocks(document))
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError, SyntaxError):
        # Not a ZIP, a ZIP without a Word document (python-docx raises ValueError for
        # another Office file), or damaged parts (lxml's XML errors are SyntaxErrors).
        # Password-protected and old binary .doc files are not ZIPs either.
        raise ExtractError(UNREADABLE) from None
    return split_pages(blocks)


def read_blocks(document: Document) -> Iterator[Block]:
    for item in document.iter_inner_content():
        images = embedded_images(document, item._element)
        if isinstance(item, Paragraph):
            text, heading = paragraph_text(item)
        else:
            text, heading = table_text(item), False
        if text or images:
            yield Block(text, heading, images)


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
    return markdown_table([[cell.text for cell in row.cells] for row in table.rows])


def embedded_images(
    document: Document, element: BaseOxmlElement
) -> tuple[ImagePart, ...]:
    """Pictures embedded in `element`: DrawingML pictures and older VML ones. Linked
    (not embedded) pictures and broken references are skipped."""
    references = [blip.get(qn("r:embed")) for blip in element.iter(qn("a:blip"))]
    references += [data.get(qn("r:id")) for data in element.iter(VML_IMAGEDATA)]
    related = document.part.related_parts
    return tuple(
        part
        for reference in references
        if reference is not None
        and isinstance(part := related.get(reference), ImagePart)
    )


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
