"""Small synthetic files generated at test time (docs/engineering/testing.md#fixtures).

Text is fake; nothing here comes from the CMS.
"""

import datetime
import json
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from io import BytesIO
from math import sin

import docx
import docx.shared
import openpyxl
import pptx
import pymupdf
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.shapes.placeholder import LayoutPlaceholder
from pptx.slide import Slide
from pptx.util import Inches

TEXT_POSITION = pymupdf.Point(72, 72)
IMAGE_RECT = pymupdf.Rect(72, 300, 112, 340)
# Pictures of text, as in a pasted screenshot: large by their pixels (T074).
LARGE_PICTURE_PX = (600, 400)
# About 5% of an A4 page, so only the pixel size makes a picture large.
PICTURE_RECT = (72, 560, 272, 693)
# 1.9% and 0.1% of an A4 page: a small diagram next to its text, and an icon (T164).
SMALL_RECT = (72, 300, 192, 380)
ICON_RECT = (500, 20, 530, 40)
FIGURE_RECT = pymupdf.Rect(72, 200, 522, 500)

# Slide layouts of python-pptx's default template.
TITLE_ONLY_LAYOUT = 5
BLANK_LAYOUT = 6


@dataclass(frozen=True)
class FakePage:
    """`text` goes in the text layer, unless `scanned`: then it is only drawn inside
    an image of the page, like a scan, and the page has no text layer.
    `image` adds a small plain picture. `picture` adds a `picture_px` picture showing
    that text at `picture_rect` (points); `transparent` gives it a mask that names a
    `Matte` colour, as in the pictures PowerPoint exports (T164). `size` is the page's width and height in
    points; A4 portrait if not given. `figure` adds a picture of a plot, another one
    for each number (T145). `table` is drawn as a ruled table (T150)."""

    text: str = ""
    figure: int = 0
    image: bool = False
    scanned: bool = False
    size: tuple[float, float] | None = None
    picture: str = ""
    picture_px: tuple[int, int] = LARGE_PICTURE_PX
    picture_rect: tuple[float, float, float, float] = PICTURE_RECT
    transparent: bool = False
    table: Sequence[Sequence[str]] = ()


def make_pdf(pages: Sequence[FakePage], password: str | None = None) -> bytes:
    with pymupdf.open() as document:
        for spec in pages:
            if spec.size is None:
                page = document.new_page()
            else:
                page = document.new_page(width=spec.size[0], height=spec.size[1])
            if spec.scanned:
                page.insert_image(page.rect, pixmap=text_image(spec.text))
            elif spec.text:
                page.insert_text(TEXT_POSITION, spec.text)
            if spec.image:
                page.insert_image(IMAGE_RECT, pixmap=plain_image())
            if spec.picture:
                picture = text_picture(spec.picture, spec.picture_px)
                if spec.transparent:
                    picture = pymupdf.Pixmap(picture, 1)
                xref = page.insert_image(
                    pymupdf.Rect(spec.picture_rect), pixmap=picture
                )
                if spec.transparent:
                    mask = document.xref_get_key(xref, "SMask")[1]
                    document.xref_set_key(int(mask.split()[0]), "Matte", "[0 0 0]")
            if spec.figure:
                page.insert_image(FIGURE_RECT, pixmap=figure_picture(spec.figure))
            if spec.table:
                draw_table(page, spec.table)
        data: bytes
        if password is None:
            data = document.tobytes()
        else:
            data = document.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                user_pw=password,
                owner_pw=password,
            )
        return data


def draw_table(
    page: pymupdf.Page, rows: Sequence[Sequence[str]], top: float = 100
) -> None:
    """A table with lines around cells of 100 by 20 points, from x = 72."""
    right, bottom = 72 + 100 * len(rows[0]), top + 20 * len(rows)
    for band in range(len(rows) + 1):
        page.draw_line((72, top + 20 * band), (right, top + 20 * band))
    for column in range(len(rows[0]) + 1):
        page.draw_line((72 + 100 * column, top), (72 + 100 * column, bottom))
    write_cells(page, rows, top)


def write_cells(
    page: pymupdf.Page, rows: Sequence[Sequence[str]], top: float = 100
) -> None:
    """The text of `draw_table` without its lines. An empty cell is left out."""
    for band, row in enumerate(rows):
        for column, cell in enumerate(row):
            if cell:
                page.insert_text((76 + 100 * column, top + 20 * band + 14), cell)


def text_image(text: str) -> pymupdf.Pixmap:
    """A rendered page holding `text`, as a picture."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(TEXT_POSITION, text, fontsize=20)
        pixmap: pymupdf.Pixmap = page.get_pixmap(dpi=150)
        return pixmap


def plain_image() -> pymupdf.Pixmap:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pixmap.clear_with(200)
    return pixmap


def figure_picture(number: int) -> pymupdf.Pixmap:
    """A picture of a plot whose curve depends on `number`."""
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=200)
        page.draw_line((30, 10), (30, 180))
        page.draw_line((30, 180), (290, 180))
        page.draw_polyline(
            [(30 + 5 * x, 100 - 60 * sin(x * number / 6)) for x in range(50)]
        )
        pixmap: pymupdf.Pixmap = page.get_pixmap(dpi=144)
        return pixmap


def text_picture(text: str, size: tuple[int, int] = LARGE_PICTURE_PX) -> pymupdf.Pixmap:
    """A picture of `size` pixels showing `text` in large letters."""
    width, height = size
    with pymupdf.open() as document:
        page = document.new_page(width=width, height=height)
        page.insert_text(pymupdf.Point(20, height / 2), text, fontsize=32)
        pixmap: pymupdf.Pixmap = page.get_pixmap(dpi=72)
        return pixmap


def text_png(text: str, size: tuple[int, int] = LARGE_PICTURE_PX) -> BytesIO:
    return BytesIO(text_picture(text, size).tobytes("png"))


def text_image_file(text: str, ext: str) -> bytes:
    """A PNG or JPG file of `text_picture`; JPG at full quality so OCR keeps spaces."""
    picture = text_picture(text)
    data: bytes = (
        picture.tobytes("jpg", jpg_quality=100)
        if ext == "jpg"
        else picture.tobytes(ext)
    )
    return data


@dataclass(frozen=True)
class FakeSlide:
    """`title` goes in the title placeholder (no placeholder if empty), each of `texts`
    in its own text box, `table` (rows of cells) in a table below them and `notes` in
    the speaker notes. `footer` adds the layout's footer placeholder holding that text.
    `image` adds a small plain picture. `picture` adds a `picture_px` picture showing
    that text, `picture_inches` wide and high (8% of the slide by default). `grouped`
    puts the text boxes and the pictures inside one group shape."""

    title: str = ""
    texts: Sequence[str] = ()
    table: Sequence[Sequence[str]] = ()
    notes: str = ""
    footer: str = ""
    image: bool = False
    grouped: bool = False
    picture: str = ""
    picture_px: tuple[int, int] = LARGE_PICTURE_PX
    picture_inches: tuple[float, float] = (3, 2)


def make_pptx(slides: Sequence[FakeSlide]) -> bytes:
    presentation = pptx.Presentation()
    for spec in slides:
        layout = TITLE_ONLY_LAYOUT if spec.title else BLANK_LAYOUT
        slide = presentation.slides.add_slide(presentation.slide_layouts[layout])
        if spec.title:
            title = slide.shapes.title
            assert title is not None
            title.text_frame.text = spec.title
        if spec.footer:
            add_footer(slide, spec.footer)
        shapes = slide.shapes.add_group_shape().shapes if spec.grouped else slide.shapes
        for index, text in enumerate(spec.texts):
            box = shapes.add_textbox(Inches(1), Inches(2 + index), Inches(6), Inches(1))
            box.text_frame.text = text
        if spec.image:
            png = BytesIO(plain_image().tobytes("png"))
            shapes.add_picture(png, Inches(7), Inches(2), Inches(0.5), Inches(0.5))
        if spec.picture:
            width, height = spec.picture_inches
            shapes.add_picture(
                text_png(spec.picture, spec.picture_px),
                Inches(0.5),
                Inches(4.5),
                Inches(width),
                Inches(height),
            )
        if spec.table:
            rows, columns = len(spec.table), len(spec.table[0])
            frame = slide.shapes.add_table(
                rows, columns, Inches(1), Inches(5), Inches(6), Inches(rows * 0.4)
            )
            for cells, row in zip(spec.table, frame.table.rows, strict=True):
                for text, cell in zip(cells, row.cells, strict=True):
                    cell.text = text
        if spec.notes:
            notes_frame = slide.notes_slide.notes_text_frame
            assert notes_frame is not None
            notes_frame.text = spec.notes
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def add_footer(slide: Slide, text: str) -> None:
    (layout_footer,) = (
        shape
        for shape in slide.slide_layout.shapes
        if isinstance(shape, LayoutPlaceholder)
        and shape.placeholder_format.type == PP_PLACEHOLDER.FOOTER
    )
    slide.shapes.clone_placeholder(layout_footer)
    (footer,) = (
        placeholder
        for placeholder in slide.placeholders
        if placeholder.placeholder_format.type == PP_PLACEHOLDER.FOOTER
    )
    footer.text_frame.text = text


@dataclass(frozen=True)
class FakeHeading:
    """A Word heading; level 0 is the Title style."""

    text: str
    level: int = 1


@dataclass(frozen=True)
class FakeTable:
    """A Word table (rows of cells); `image` adds a small plain picture to its last
    cell."""

    rows: Sequence[Sequence[str]]
    image: bool = False


@dataclass(frozen=True)
class FakeImage:
    """A picture in its own Word paragraph: small and plain, or of `px` pixels showing
    `text` if given, `inches` wide, or the plot of `figure` (as in `FakePage`)."""

    text: str = ""
    px: tuple[int, int] = LARGE_PICTURE_PX
    inches: float = 3
    figure: int = 0


# A plain string is a body paragraph.
FakeBlock = str | FakeHeading | FakeTable | FakeImage


def make_docx(blocks: Sequence[FakeBlock]) -> bytes:
    document = docx.Document()
    for block in blocks:
        if isinstance(block, str):
            document.add_paragraph(block)
        elif isinstance(block, FakeHeading):
            document.add_heading(block.text, block.level)
        elif isinstance(block, FakeTable):
            rows, columns = len(block.rows), len(block.rows[0])
            table = document.add_table(rows, columns)
            for cells, row in zip(block.rows, table.rows, strict=True):
                for text, cell in zip(cells, row.cells, strict=True):
                    cell.text = text
            if block.image:
                run = table.rows[-1].cells[-1].paragraphs[0].add_run()
                run.add_picture(plain_png(), width=docx.shared.Inches(1))
        elif block.figure:
            figure = BytesIO(figure_picture(block.figure).tobytes("png"))
            document.add_picture(figure, width=docx.shared.Inches(3))
        elif block.text:
            png = text_png(block.text, block.px)
            document.add_picture(png, width=docx.shared.Inches(block.inches))
        else:
            document.add_picture(plain_png(), width=docx.shared.Inches(1))
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def plain_png() -> BytesIO:
    return BytesIO(plain_image().tobytes("png"))


# A value Excel stores in a cell; `None` leaves the cell empty.
FakeCellValue = str | int | float | datetime.date | datetime.time | None


@dataclass(frozen=True)
class FakeSheet:
    """An Excel worksheet named `name` holding `rows` from A1. `merged` lists ranges
    to merge (`"A2:A3"`), `formats` sets number formats by cell (`{"B2": "0%"}`)."""

    name: str
    rows: Sequence[Sequence[FakeCellValue]] = ()
    merged: Sequence[str] = ()
    formats: Mapping[str, str] = field(default_factory=dict)
    hidden: bool = False


def make_xlsx(sheets: Sequence[FakeSheet]) -> bytes:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)  # type: ignore[arg-type]
    for spec in sheets:
        sheet = workbook.create_sheet(spec.name)
        for row in spec.rows:
            sheet.append(list(row))
        for cell_range in spec.merged:
            sheet.merge_cells(cell_range)
        for coordinate, number_format in spec.formats.items():
            sheet[coordinate].number_format = number_format
        if spec.hidden:
            sheet.sheet_state = "hidden"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def make_zip(
    entries: Sequence[tuple[str, bytes]], compression: int = zipfile.ZIP_DEFLATED
) -> bytes:
    """A ZIP holding each `(name, data)` entry."""
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def make_ipynb(cells: Sequence[Mapping[str, object]]) -> bytes:
    """A notebook (format 4) with `cells` as they are stored in the file."""
    return json.dumps(
        {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    ).encode()


def code_cell(source: str, *outputs: Mapping[str, object]) -> dict[str, object]:
    return {
        "cell_type": "code",
        "execution_count": 1,
        "metadata": {},
        "source": source.splitlines(keepends=True),
        "outputs": outputs,
    }


def markdown_cell(source: str) -> dict[str, object]:
    return {"cell_type": "markdown", "metadata": {}, "source": source}


def printed_output(text: str) -> dict[str, object]:
    return {"output_type": "stream", "name": "stdout", "text": text}


def display_output(**data: str) -> dict[str, object]:
    """An output stored in several forms: `text_plain="1"`, `image_png="iVBOR..."`."""
    forms = {kind.replace("_", "/", 1): value for kind, value in data.items()}
    return {"output_type": "display_data", "metadata": {}, "data": forms}


# Office equations ----------------------------------------------------------------

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def math(name: str, *children: str, **properties: str) -> str:
    """One OMML element, such as `math("f", math("num", ...), math("den", ...))`, with
    its `m:<name>Pr` properties."""
    settings = "".join(f'<m:{key} m:val="{val}"/>' for key, val in properties.items())
    settings = f"<m:{name}Pr>{settings}</m:{name}Pr>" if settings else ""
    return f"<m:{name}>{settings}{''.join(children)}</m:{name}>"


def math_text(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def equation(*parts: str) -> str:
    return f'<m:oMath xmlns:m="{MATH_NS}">{"".join(parts)}</m:oMath>'


QUADRATIC = equation(
    math_text("x="),
    math(
        "f",
        math(
            "num",
            math_text("-b\N{PLUS-MINUS SIGN}"),
            math(
                "rad",
                math("deg"),
                math(
                    "e",
                    math(
                        "sSup", math("e", math_text("b")), math("sup", math_text("2"))
                    ),
                    math_text("-4ac"),
                ),
                degHide="1",
            ),
        ),
        math("den", math_text("2a")),
    ),
)
QUADRATIC_TEXT = "x=(-b\N{PLUS-MINUS SIGN}\N{SQUARE ROOT}(b^2-4ac))/2a"
