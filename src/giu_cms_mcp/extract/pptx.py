"""PowerPoint text per slide with python-pptx (D07).

Each slide becomes one page (`Slide n` in `read_file`): its title, then the text of
its other shapes in the slide's shape order (groups included), tables as Markdown
tables, and the speaker notes last under `[Speaker notes]`. Slide text never needs
OCR or LibreOffice; slide images are rendered on demand from the kept original (D12).
The pictures worth reading (`embedded.py`) are counted for the `ocr` job, which adds
their text (T074).

Equations are written as one line of text (`equations.py`), charts as a table of their
values and SmartArt as its lines of text. A slide with a picture, chart, SmartArt,
embedded object, picture fill or a diagram drawn with arrows counts as having images,
so the reader is pointed to `view_page` (T144).

PowerPoint wraps newer content (a text box with an equation, ink) in
`mc:AlternateContent`: a `Choice` with the content and a `Fallback`, often a picture of
it, for older programs. Only one of the two is read.
"""

from collections.abc import Iterator
from functools import lru_cache, partial
from io import BytesIO
from typing import Any, Literal
from zipfile import BadZipFile

import pptx
from openpyxl.styles.numbers import is_date_format
from openpyxl.utils.datetime import from_excel
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.exc import PackageNotFoundError
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.parts.presentation import PresentationPart
from pptx.presentation import Presentation
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.shapes.shapetree import SlideShapeFactory
from pptx.slide import Slide
from pptx.table import Table

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    ShownPicture,
    candidates,
    is_large,
    log_unreadable,
    picture_pixels,
    pictures_to_read,
)
from giu_cms_mcp.extract.equations import equation_text, is_equation
from giu_cms_mcp.extract.markdown import markdown_table, text_lines
from giu_cms_mcp.extract.visuals import Level

# Which of a slide's pictures OCR always reads (the large ones, as `is_read_on`).
# Picture fills and metafiles are never read.
type PicturesRead = Literal["all", "some", "none"]

NOTES_HEADING = "[Speaker notes]"

# Repeated on every slide and carry no content of their own.
SKIPPED_PLACEHOLDERS = {
    PP_PLACEHOLDER.DATE,
    PP_PLACEHOLDER.FOOTER,
    PP_PLACEHOLDER.SLIDE_NUMBER,
}

MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
DECORATIVE = "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative"
DGM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}"
EQUATION = "{http://schemas.microsoft.com/office/drawing/2010/main}m"
SHAPE_TAGS = frozenset(
    qn(f"p:{name}") for name in ("sp", "grpSp", "graphicFrame", "cxnSp", "pic")
)

# Longer charts are measurements, not something to read point by point.
MAX_CHART_ROWS = 100
# Arrows, connectors that join shapes, and freehand shapes that make a diagram. One
# alone is often just a pointer.
MIN_DIAGRAM_PARTS = 2


def extract_pptx(data: bytes) -> list[Page]:
    presentation = open_presentation(data)
    slides = list(presentation.slides)
    if not slides:
        raise ExtractError("The PowerPoint file has no slides.")
    log_unreadable(
        [
            "unknown format"
            for slide in slides
            for picture in embedded_pictures(slide)
            if pixel_size(picture) is None
        ]
    )
    chosen = deck_pictures(presentation)
    return [
        Page(
            page_no=number,
            text=slide_text(slide),
            has_images=needs_viewing(slide),
            large_images=len(chosen[number - 1]),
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


def embedded_pictures(slide: Slide) -> list[Picture]:
    """The slide's pictures in shape order (groups included), without linked ones."""
    return [
        shape
        for shape in walk(slide)
        if isinstance(shape, Picture) and shape._element.blip_rId is not None
    ]


def pixel_size(picture: Picture) -> tuple[int, int] | None:
    """`None` for a picture in an unknown format or with a broken reference."""
    try:
        width, height = picture.image.size
    # The file's own image parts are untrusted.
    except Exception:  # noqa: BLE001
        return None
    return width, height


def shown_pictures(slide: Slide, area: int | None) -> list[ShownPicture]:
    """The `candidates` among the slide's `embedded_pictures`."""
    shown = []
    for index, picture in enumerate(embedded_pictures(slide)):
        size = pixel_size(picture)
        if size is None:
            continue
        share = (picture.width or 0) * (picture.height or 0) / area if area else 0.0
        shown.append(
            ShownPicture(index, picture.image.sha1, is_large(*size, share), share)
        )
    return candidates(shown)


def deck_pictures(presentation: Presentation) -> list[list[int]]:
    """`pictures_to_read` of the whole deck."""
    area = slide_area(presentation)
    return pictures_to_read(
        [shown_pictures(slide, area) for slide in presentation.slides]
    )


# For the `ocr` job, which asks slide by slide. By the deck's part: a `Presentation`
# can't be a key.
@lru_cache(maxsize=1)
def cached_pictures(part: PresentationPart) -> list[list[int]]:
    return deck_pictures(part.presentation)


def slide_pictures(presentation: Presentation, slide_no: int) -> list[EmbeddedPicture]:
    """The pictures OCR reads on slide `slide_no` (1-based), in shape order."""
    pictures = embedded_pictures(presentation.slides[slide_no - 1])
    images = [
        pictures[index].image
        for index in cached_pictures(presentation.part)[slide_no - 1]
    ]
    return [
        EmbeddedPicture(image.sha1, partial(picture_pixels, image.blob))
        for image in images
    ]


def slide_text(slide: Slide) -> str:
    shapes = list(walk(slide))
    title = next((shape for shape in shapes if is_title(shape)), None)
    blocks = [shape_text(title)] if title is not None else []
    blocks += [shape_text(shape) for shape in shapes if shape is not title]
    if slide.has_notes_slide:
        notes_frame = slide.notes_slide.notes_text_frame
        notes = body_text(notes_frame._txBody) if notes_frame is not None else ""
        if notes:
            blocks.append(f"{NOTES_HEADING}\n{notes}")
    return clean_text("\n\n".join(block for block in blocks if block))


def is_title(shape: BaseShape) -> bool:
    return shape.is_placeholder and shape.placeholder_format.idx == 0


def walk(slide: Slide) -> Iterator[BaseShape]:
    """The slide's shapes in order, with the shapes inside groups in place of the
    group."""

    def inside(shapes: Any) -> Iterator[BaseShape]:
        for element in shape_elements(shapes._element):
            shape = SlideShapeFactory(element, shapes)
            if isinstance(shape, GroupShape):
                yield from inside(shape.shapes)
            else:
                yield shape

    return inside(slide.shapes)


def shape_elements(parent: Any) -> Iterator[Any]:
    for child in parent.iterchildren("{*}*"):
        if child.tag in SHAPE_TAGS:
            yield child
        elif child.tag == MC + "AlternateContent":
            for branch in child.iterchildren(MC + "Choice", MC + "Fallback"):
                found = list(shape_elements(branch))
                if found:
                    yield from found
                    break


def shape_text(shape: BaseShape) -> str:
    if shape.is_placeholder and shape.placeholder_format.type in SKIPPED_PLACEHOLDERS:
        return ""
    if isinstance(shape, GraphicFrame):
        if shape.has_table:
            return table_text(shape.table)
        try:
            return chart_text(shape) if shape.has_chart else smart_art_text(shape)
        # A missing or damaged part of an untrusted file: the slide is still flagged
        # for `view_page`.
        except (AttributeError, KeyError, SyntaxError, TypeError, ValueError):
            return ""
    if isinstance(shape, Shape) and shape.has_text_frame:
        return body_text(shape.text_frame._txBody)
    return ""


def table_text(table: Table) -> str:
    return markdown_table(
        [[body_text(cell._tc.txBody) for cell in row.cells] for row in table.rows]
    )


def body_text(body: Any) -> str:
    """The paragraphs of a text box, table cell or notes page, equations included."""
    if body is None:
        return ""
    return text_lines("\n".join(map(paragraph_text, body.iterchildren(qn("a:p")))))


def paragraph_text(paragraph: Any) -> str:
    texts = []
    for child in paragraph.iterchildren("{*}*"):
        if child.tag in (qn("a:r"), qn("a:br"), qn("a:fld")):
            texts.append(child.text)
        elif child.tag == EQUATION:
            texts += [equation_text(math) for math in child if is_equation(math)]
        elif child.tag == MC + "AlternateContent":
            texts += [
                paragraph_text(branch) for branch in child.iterchildren(MC + "Choice")
            ][:1]
    return "".join(texts)


# Charts, SmartArt and diagrams ---------------------------------------------------


def chart_text(frame: GraphicFrame) -> str:
    """The chart's titles and its values as a table: a column of categories (or x
    values), then one column per series."""
    chart = frame.chart._chartSpace
    titles = [
        " ".join(text_lines("".join(part.itertext(qn("a:t")))).splitlines())
        for part in chart.iter(qn("c:title"))
    ]
    heading = ", ".join(title for title in titles if title)
    columns: list[tuple[str, dict[int, str]]] = []
    shared: dict[int, str] = {}
    for number, series in enumerate(chart.iter(qn("c:ser")), start=1):
        for name, label in (("c:cat", "Category"), ("c:xVal", "x")):
            values = points(series.find(qn(name)))
            if values and values != shared:
                columns.append((label, values))
                shared = values
        name = " ".join(points(series.find(qn("c:tx"))).values())
        for tag in ("c:val", "c:yVal", "c:bubbleSize"):
            if values := points(series.find(qn(tag))):
                label = name or f"Series {number}"
                size = " (size)" if tag == "c:bubbleSize" else ""
                columns.append((label + size, values))
    numbers = sorted({number for _, values in columns for number in values})
    rows = [[label for label, _ in columns]]
    rows += [
        [values.get(number, "") for _, values in columns]
        for number in numbers[:MAX_CHART_ROWS]
    ]
    lines = [f"[Chart: {heading}]" if heading else "[Chart]"]
    if columns:
        lines.append(markdown_table(rows))
    if len(numbers) > MAX_CHART_ROWS:
        lines.append(f"[... {len(numbers) - MAX_CHART_ROWS} more rows left out ...]")
    return "\n".join(lines)


def points(data: Any) -> dict[int, str]:
    """The values PowerPoint keeps with the chart, by position. Categories on several
    levels are joined, the outer level first."""
    if data is None:
        return {}
    found: dict[int, str] = {}
    levels = list(data.iter(qn("c:lvl"))) or [data]
    for level in levels:
        for point in level.iter(qn("c:pt")):
            index = int(point.get("idx"))
            code = point.get("formatCode") or data.findtext(".//" + qn("c:formatCode"))
            text = value_text(point.findtext(qn("c:v")) or "", code)
            found[index] = f"{text} {found[index]}" if index in found else text
    if not found and (text := data.findtext(qn("c:v"))):
        found[0] = text
    return found


def value_text(value: str, number_format: str | None) -> str:
    """A number without floating-point noise (`0.30000000000000004`), or a date."""
    if number_format is None:
        return value
    try:
        number = float(value)
        if is_date_format(number_format):
            return str(from_excel(number)).removesuffix(" 00:00:00")
    except (ValueError, OverflowError, TypeError):
        return value
    return f"{number:.10g}"


def smart_art_text(frame: GraphicFrame) -> str:
    """The text of a SmartArt graphic, which is in a file part of its own; `""` for
    other graphics (embedded objects)."""
    parts = frame._element.find(".//" + DGM + "relIds")
    if parts is None:
        return ""
    data = parse_xml(frame.part.related_part(parts.get(qn("r:dm"))).blob)
    texts = [body_text(body) for body in data.iter(DGM + "t")]
    return "\n".join(text for text in texts if text)


def needs_viewing(slide: Slide) -> bool:
    """Whether the slide shows something its text can't carry."""
    diagram_parts = 0
    for shape in walk(slide):
        if isinstance(shape, Picture):
            return True
        if isinstance(shape, GraphicFrame) and not shape.has_table:
            return True
        if next(shape._element.iter(qn("a:blipFill")), None) is not None:
            return True
        diagram_parts += is_diagram_part(shape._element)
    if diagram_parts >= MIN_DIAGRAM_PARTS:
        return True
    background = slide._element.find(".//" + qn("p:bg"))
    return (
        background is not None
        and next(background.iter(qn("a:blip")), None) is not None
        and not slide_text(slide)
    )


def look_at_slides(data: bytes) -> list[tuple[Level, PicturesRead]]:
    """What the deck itself says about each slide (T145): a chart, SmartArt or an
    embedded object is `important`, shapes that make a diagram are `maybe`. The
    pictures and the drawn slide are judged like a PDF page (`extract.visuals`), which
    needs to know the pictures OCR reads: it reads them from the deck, not from the
    drawn slide."""
    presentation = open_presentation(data)
    area = slide_area(presentation)
    return [
        (slide_level(slide), pictures_read(slide, area))
        for slide in presentation.slides
    ]


def pictures_read(slide: Slide, area: int | None) -> PicturesRead:
    read = sum(picture.large for picture in shown_pictures(slide, area))
    shown = sum(
        isinstance(shape, Picture)
        or next(shape._element.iter(qn("a:blipFill")), None) is not None
        for shape in walk(slide)
    )
    if read == shown:
        return "all"
    return "some" if read else "none"


def slide_level(slide: Slide) -> Level:
    diagram_parts = 0
    for shape in walk(slide):
        if isinstance(shape, GraphicFrame) and not shape.has_table:
            return "important"
        diagram_parts += is_diagram_part(shape._element)
    return "maybe" if diagram_parts >= MIN_DIAGRAM_PARTS else "none"


def is_diagram_part(element: Any) -> bool:
    marks = element.iter(DECORATIVE)
    if any(mark.get("val") in ("1", "true") for mark in marks):
        return False
    ends = element.iter(qn("a:headEnd"), qn("a:tailEnd"))
    preset = element.find(".//" + qn("a:prstGeom"))
    return (
        any(end.get("type", "none") != "none" for end in ends)
        or next(element.iter(qn("a:stCxn"), qn("a:endCxn"), qn("a:custGeom")), None)
        is not None
        or (preset is not None and "arrow" in preset.get("prst", "").lower())
    )
