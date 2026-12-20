"""Small synthetic files generated at test time (docs/engineering/testing.md#fixtures).

Text is fake; nothing here comes from the CMS.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO

import docx
import docx.shared
import pptx
import pymupdf
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.shapes.placeholder import LayoutPlaceholder
from pptx.slide import Slide
from pptx.util import Inches

TEXT_POSITION = pymupdf.Point(72, 72)
IMAGE_RECT = pymupdf.Rect(72, 300, 272, 500)

# Slide layouts of python-pptx's default template.
TITLE_ONLY_LAYOUT = 5
BLANK_LAYOUT = 6


@dataclass(frozen=True)
class FakePage:
    """`text` goes in the text layer, unless `scanned`: then it is only drawn inside
    an image of the page, like a scan, and the page has no text layer.
    `image` adds a small plain picture."""

    text: str = ""
    image: bool = False
    scanned: bool = False


def make_pdf(pages: Sequence[FakePage], password: str | None = None) -> bytes:
    with pymupdf.open() as document:
        for spec in pages:
            page = document.new_page()
            if spec.scanned:
                page.insert_image(page.rect, pixmap=text_image(spec.text))
            elif spec.text:
                page.insert_text(TEXT_POSITION, spec.text)
            if spec.image:
                page.insert_image(IMAGE_RECT, pixmap=plain_image())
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


@dataclass(frozen=True)
class FakeSlide:
    """`title` goes in the title placeholder (no placeholder if empty), each of `texts`
    in its own text box, `table` (rows of cells) in a table below them and `notes` in
    the speaker notes. `footer` adds the layout's footer placeholder holding that text.
    `image` adds a small plain picture. `grouped` puts the text boxes and the picture
    inside one group shape."""

    title: str = ""
    texts: Sequence[str] = ()
    table: Sequence[Sequence[str]] = ()
    notes: str = ""
    footer: str = ""
    image: bool = False
    grouped: bool = False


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
            shapes.add_picture(png, Inches(7), Inches(2), Inches(2), Inches(2))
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
    """A small plain picture in its own Word paragraph."""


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
        else:
            document.add_picture(plain_png(), width=docx.shared.Inches(1))
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def plain_png() -> BytesIO:
    return BytesIO(plain_image().tobytes("png"))
