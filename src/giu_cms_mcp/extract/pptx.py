"""PowerPoint text per slide with python-pptx (D07).

Each slide becomes one page (`Slide n` in `read_file`): its title, then the text of
its other shapes in the slide's shape order (groups included), tables as Markdown
tables, and the speaker notes last under `[Speaker notes]`. Slide text never needs
OCR or LibreOffice; slide images are rendered on demand from the kept original (D12).
"""

from collections.abc import Iterator
from io import BytesIO
from zipfile import BadZipFile

import pptx
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.exc import PackageNotFoundError
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.slide import Slide
from pptx.table import Table

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text

NOTES_HEADING = "[Speaker notes]"

# Repeated on every slide and carry no content of their own.
SKIPPED_PLACEHOLDERS = {
    PP_PLACEHOLDER.DATE,
    PP_PLACEHOLDER.FOOTER,
    PP_PLACEHOLDER.SLIDE_NUMBER,
}


def extract_pptx(data: bytes) -> list[Page]:
    try:
        presentation = pptx.Presentation(BytesIO(data))
        slides = list(presentation.slides)
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError, SyntaxError):
        # Not a ZIP, a ZIP without a presentation, or damaged parts (lxml's XML errors
        # are SyntaxErrors). Password-protected decks are not ZIPs either.
        raise ExtractError("The file is not a readable PowerPoint file.") from None
    if not slides:
        raise ExtractError("The PowerPoint file has no slides.")
    return [
        Page(
            page_no=number,
            text=slide_text(slide),
            has_images=any(isinstance(shape, Picture) for shape in walk(slide)),
        )
        for number, slide in enumerate(slides, start=1)
    ]


def slide_text(slide: Slide) -> str:
    title = slide.shapes.title
    blocks = [shape_text(title)] if title is not None else []
    blocks += [
        shape_text(shape)
        for shape in walk(slide)
        if title is None or shape.shape_id != title.shape_id
    ]
    if slide.has_notes_slide:
        notes_frame = slide.notes_slide.notes_text_frame
        notes = text_lines(notes_frame.text) if notes_frame is not None else ""
        if notes:
            blocks.append(f"{NOTES_HEADING}\n{notes}")
    return clean_text("\n\n".join(block for block in blocks if block))


def walk(slide: Slide) -> Iterator[BaseShape]:
    """The slide's shapes in order, with the shapes inside groups in place of the
    group."""

    def inside(shapes: Iterator[BaseShape]) -> Iterator[BaseShape]:
        for shape in shapes:
            if isinstance(shape, GroupShape):
                yield from inside(iter(shape.shapes))
            else:
                yield shape

    return inside(iter(slide.shapes))


def shape_text(shape: BaseShape) -> str:
    if shape.is_placeholder and shape.placeholder_format.type in SKIPPED_PLACEHOLDERS:
        return ""
    if isinstance(shape, GraphicFrame) and shape.has_table:
        return markdown_table(shape.table)
    if isinstance(shape, Shape) and shape.has_text_frame:
        return text_lines(shape.text_frame.text)
    return ""


def text_lines(text: str) -> str:
    """One line per paragraph or line break, without empty lines."""
    lines = (line.strip() for line in text.replace("\v", "\n").splitlines())
    return "\n".join(line for line in lines if line)


def markdown_table(table: Table) -> str:
    """The first row is the header row, as in most slide tables."""
    rows = [[cell_text(cell.text) for cell in row.cells] for row in table.rows]
    if not rows or not rows[0]:
        return ""
    lines = [markdown_row(rows[0]), markdown_row(["---"] * len(rows[0]))]
    lines += [markdown_row(row) for row in rows[1:]]
    return "\n".join(lines)


def markdown_row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def cell_text(text: str) -> str:
    return " ".join(text_lines(text).splitlines()).replace("|", "\\|")
