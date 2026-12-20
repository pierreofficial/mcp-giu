"""PowerPoint text per slide with python-pptx (D07).

Each slide becomes one page (`Slide n` in `read_file`): its title, then the text of
its other shapes in the slide's shape order (groups included), tables as Markdown
tables, and the speaker notes last under `[Speaker notes]`. Slide text never needs
OCR or LibreOffice; slide images are rendered on demand from the kept original (D12).
Large pictures on a slide are counted for the `ocr` job, which adds their text (T074).
"""

from collections.abc import Iterator
from functools import partial
from io import BytesIO
from zipfile import BadZipFile

import pptx
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.exc import PackageNotFoundError
from pptx.presentation import Presentation
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.slide import Slide
from pptx.table import Table

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import EmbeddedPicture, is_large, picture_pixels
from giu_cms_mcp.extract.markdown import markdown_table, text_lines

NOTES_HEADING = "[Speaker notes]"

# Repeated on every slide and carry no content of their own.
SKIPPED_PLACEHOLDERS = {
    PP_PLACEHOLDER.DATE,
    PP_PLACEHOLDER.FOOTER,
    PP_PLACEHOLDER.SLIDE_NUMBER,
}


def extract_pptx(data: bytes) -> list[Page]:
    presentation = open_presentation(data)
    slides = list(presentation.slides)
    if not slides:
        raise ExtractError("The PowerPoint file has no slides.")
    area = slide_area(presentation)
    return [
        Page(
            page_no=number,
            text=slide_text(slide),
            has_images=any(isinstance(shape, Picture) for shape in walk(slide)),
            large_images=len(large_pictures(slide, area)),
        )
        for number, slide in enumerate(slides, start=1)
    ]


def open_presentation(data: bytes) -> Presentation:
    try:
        presentation = pptx.Presentation(BytesIO(data))
        # Reads every slide part, so damaged slides fail here.
        list(presentation.slides)
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError, SyntaxError):
        # Not a ZIP, a ZIP without a presentation, or damaged parts (lxml's XML errors
        # are SyntaxErrors). Password-protected decks are not ZIPs either.
        raise ExtractError("The file is not a readable PowerPoint file.") from None
    return presentation


def slide_area(presentation: Presentation) -> int | None:
    width, height = presentation.slide_width, presentation.slide_height
    return width * height if width and height else None


def large_pictures(slide: Slide, area: int | None) -> list[Picture]:
    """The slide's large pictures in shape order (groups included)."""
    pictures = []
    for shape in walk(slide):
        if not isinstance(shape, Picture):
            continue
        try:
            width, height = shape.image.size
        # Linked pictures have no image, and the file's own image parts are untrusted.
        except Exception:  # noqa: BLE001, S112
            continue
        share = (shape.width or 0) * (shape.height or 0) / area if area else None
        if is_large(width, height, share):
            pictures.append(shape)
    return pictures


def slide_pictures(presentation: Presentation, slide_no: int) -> list[EmbeddedPicture]:
    """The large pictures of slide `slide_no` (1-based), as `large_pictures` lists
    them."""
    slide = presentation.slides[slide_no - 1]
    return [
        EmbeddedPicture(picture.image.sha1, partial(picture_pixels, picture.image.blob))
        for picture in large_pictures(slide, slide_area(presentation))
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
        return table_text(shape.table)
    if isinstance(shape, Shape) and shape.has_text_frame:
        return text_lines(shape.text_frame.text)
    return ""


def table_text(table: Table) -> str:
    return markdown_table([[cell.text for cell in row.cells] for row in table.rows])
