"""PowerPoint text extraction on generated PPTX files."""

import itertools
import zipfile
from collections.abc import Callable
from io import BytesIO
from typing import Any

import pptx
import pytest
from generated_files import (
    QUADRATIC,
    QUADRATIC_TEXT,
    FakeSlide,
    make_pptx,
    plain_image,
)
from pptx.chart import data as pptx_chart_data
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.slide import Slide
from pptx.util import Inches

from giu_cms_mcp.extract import Page, extract_file, extractor_for
from giu_cms_mcp.extract.base import ExtractError
from giu_cms_mcp.extract.pptx import extract_pptx, look_at_slides


def test_one_page_per_slide_with_title_text_table_and_notes() -> None:
    data = make_pptx(
        [
            FakeSlide(
                title="Fake lecture one",
                texts=["First point\nSecond point", "Another box"],
                table=[["Week", "Topic"], ["1", "Fake intro"], ["2", "Fake loops"]],
                notes="Say hello to the fake class.",
                footer="Fake course footer",
            ),
            FakeSlide(title="Fake lecture two", texts=["Only text"]),
        ]
    )
    assert extract_pptx(data) == [
        Page(
            page_no=1,
            text=(
                "Fake lecture one\n\n"
                "First point\nSecond point\n\n"
                "Another box\n\n"
                "| Week | Topic |\n"
                "| --- | --- |\n"
                "| 1 | Fake intro |\n"
                "| 2 | Fake loops |\n\n"
                "[Speaker notes]\n"
                "Say hello to the fake class."
            ),
        ),
        Page(page_no=2, text="Fake lecture two\n\nOnly text"),
    ]


def test_slides_with_pictures_are_flagged() -> None:
    data = make_pptx(
        [
            FakeSlide(title="Text only"),
            FakeSlide(title="Diagram", image=True),
            FakeSlide(texts=["In a group"], image=True, grouped=True),
        ]
    )
    pages = extract_pptx(data)
    assert [page.has_images for page in pages] == [False, True, True]
    assert pages[2].text == "In a group"


def test_slides_never_need_ocr() -> None:
    # Slide text never depends on OCR or LibreOffice (D07), even with no text.
    data = make_pptx([FakeSlide(), FakeSlide(image=True)])
    assert extract_pptx(data) == [
        Page(page_no=1, text=""),
        Page(page_no=2, text="", has_images=True),
    ]


def test_table_cells_stay_on_one_markdown_row() -> None:
    data = make_pptx([FakeSlide(table=[["A | B", "Two\nlines"], ["", "x"]])])
    assert extract_pptx(data)[0].text == (
        "| A \\| B | Two lines |\n| --- | --- |\n|  | x |"
    )


def damaged_slide_xml() -> bytes:
    """A real deck whose first slide's XML is cut short."""
    source = zipfile.ZipFile(BytesIO(make_pptx([FakeSlide(title="Fake")])))
    output = BytesIO()
    with source, zipfile.ZipFile(output, "w") as damaged:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "ppt/slides/slide1.xml":
                data = data[: len(data) // 2]
            damaged.writestr(item, data)
    return output.getvalue()


@pytest.mark.parametrize(
    "data", [b"", b"not a pptx", make_pptx([])[:100], damaged_slide_xml()]
)
def test_unreadable_pptx_raises_a_safe_error(data: bytes) -> None:
    with pytest.raises(ExtractError) as excinfo:
        extract_pptx(data)
    assert str(excinfo.value) == "The file is not a readable PowerPoint file."


def test_pptx_with_no_slides_raises_a_safe_error() -> None:
    with pytest.raises(ExtractError) as excinfo:
        extract_pptx(make_pptx([]))
    assert str(excinfo.value) == "The PowerPoint file has no slides."


@pytest.mark.parametrize("ext", ["pptx", "PPTX", ".pptx"])
def test_dispatch_by_extension(ext: str) -> None:
    assert extractor_for(ext) is extract_pptx
    data = make_pptx([FakeSlide(title="Fake")])
    assert extract_file(ext, data) == [Page(1, "Fake")]


# Wrapped shapes, equations and drawings (T144) -------------------------------------

# python-pptx has no types for these.
CHART_DATA: Any = pptx_chart_data
BOX = (Inches(1), Inches(1), Inches(4), Inches(2))
NAMESPACES = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
    'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
)
EQUATION_RUN = f"<a14:m>{QUADRATIC}</a14:m>"


def slide_page(edit: Callable[[Slide], object], spec: FakeSlide | None = None) -> Page:
    """The extracted page of a one-slide deck changed by `edit`."""
    deck = pptx.Presentation(BytesIO(make_pptx([spec or FakeSlide()])))
    edit(deck.slides[0])
    output = BytesIO()
    deck.save(output)
    (page,) = extract_pptx(output.getvalue())
    return page


def add_xml(slide: Slide, xml: str) -> None:
    root = parse_xml(f"<root {NAMESPACES}>{xml}</root>")
    slide.shapes._spTree.append(root[0])


def text_box_xml(*paragraphs: str) -> str:
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="90" name="Box"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
        "</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/>"
        + "".join(f"<a:p>{paragraph}</a:p>" for paragraph in paragraphs)
        + "</p:txBody></p:sp>"
    )


def wrapped(choice: str, fallback: str) -> str:
    return (
        f'<mc:AlternateContent><mc:Choice Requires="a14">{choice}</mc:Choice>'
        f"<mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent>"
    )


def run(text: str) -> str:
    return f"<a:r><a:t>{text}</a:t></a:r>"


def test_a_wrapped_box_gives_its_text_and_equation_once() -> None:
    box = text_box_xml(run("Fake roots: ") + EQUATION_RUN, run("Fake next line"))
    page = slide_page(
        lambda slide: add_xml(slide, wrapped(box, text_box_xml(run("Fake roots:")))),
        FakeSlide(title="Fake title", texts=["Fake before"]),
    )
    assert page.text == (
        f"Fake title\n\nFake before\n\nFake roots: {QUADRATIC_TEXT}\nFake next line"
    )
    assert not page.has_images


def test_the_fallback_is_read_when_the_choice_has_no_shape() -> None:
    ink = wrapped("<p:contentPart/>", text_box_xml(run("Fake fallback")))
    assert slide_page(lambda slide: add_xml(slide, ink)).text == "Fake fallback"


def test_an_equation_in_a_normal_box_and_a_wrapped_equation_are_read() -> None:
    box = text_box_xml(
        run("One ") + EQUATION_RUN, run("Two ") + wrapped(EQUATION_RUN, run("image"))
    )
    page = slide_page(lambda slide: add_xml(slide, box))
    assert page.text == f"One {QUADRATIC_TEXT}\nTwo {QUADRATIC_TEXT}"


def add_bar_chart(slide: Any) -> None:
    data = CHART_DATA.CategoryChartData()
    data.categories = ["Fake A", "Fake B"]
    data.add_series("Midterm", (0.1 + 0.2, 7))
    data.add_series("Final", (4, None))
    frame = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, *BOX, data)
    frame.chart.chart_title.text_frame.text = "Fake grades"


def test_chart_values_are_read_and_the_slide_is_flagged() -> None:
    page = slide_page(add_bar_chart)
    assert page.text == (
        "[Chart: Fake grades]\n"
        "| Category | Midterm | Final |\n"
        "| --- | --- | --- |\n"
        "| Fake A | 0.3 | 4 |\n"
        "| Fake B | 7 |  |"
    )
    assert page.has_images


def test_a_long_chart_is_cut_with_a_note() -> None:
    def add_scatter(slide: Slide) -> None:
        data = CHART_DATA.XyChartData()
        series = data.add_series("Fake run")
        for number in range(130):
            series.add_data_point(number, number * 2)
        slide.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, *BOX, data)

    text = slide_page(add_scatter).text
    assert "| x | Fake run |" in text
    assert "| 99 | 198 |" in text
    assert "| 100 | 200 |" not in text
    assert text.endswith("[... 30 more rows left out ...]")


def add_smart_art(slide: Slide) -> None:
    data = (
        f"<dgm:dataModel {NAMESPACES}><dgm:ptLst>"
        + "".join(
            f"<dgm:pt><dgm:t><a:bodyPr/><a:p>{run(text)}</a:p></dgm:t></dgm:pt>"
            for text in ("Fake plan", "", "Fake build")
        )
        + "</dgm:ptLst></dgm:dataModel>"
    )
    part = Part(
        PackURI("/ppt/diagrams/data1.xml"),
        "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
        slide.part.package,
        data.encode(),
    )
    add_graphic(slide, f'<dgm:relIds r:dm="{slide.part.relate_to(part, "fake")}"/>')


def add_graphic(slide: Slide, content: str) -> None:
    add_xml(
        slide,
        '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="91" name="Graphic"/>'
        "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm/><a:graphic>"
        f'<a:graphicData uri="fake">{content}</a:graphicData></a:graphic>'
        "</p:graphicFrame>",
    )


def add_picture_fill(slide: Slide) -> None:
    png = BytesIO(plain_image().tobytes("png"))
    _, relation = slide.part.get_or_add_image_part(png)
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *BOX)
    fill = parse_xml(
        f'<root {NAMESPACES}><a:blipFill><a:blip r:embed="{relation}"/>'
        "</a:blipFill></root>"
    )[0]
    shape._element.spPr.append(fill)


def add_arrows(slide: Slide, count: int = 2) -> None:
    for _ in range(count):
        slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, *BOX)


def add_joined_boxes(slide: Any) -> None:
    boxes = [slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *BOX) for _ in range(3)]
    for start, end in itertools.pairwise(boxes):
        line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *BOX)
        line.begin_connect(start, 3)
        line.end_connect(end, 1)


def add_decoration(slide: Slide) -> None:
    slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *BOX).text_frame.text = "Fake box"
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *BOX)
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *BOX)
    slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, *BOX)


@pytest.mark.parametrize(
    ("edit", "text", "flagged"),
    [
        (add_smart_art, "Fake plan\nFake build", True),
        (lambda slide: add_graphic(slide, "<p:oleObj/>"), "", True),
        (lambda slide: add_graphic(slide, '<dgm:relIds r:dm="rId99"/>'), "", True),
        (add_picture_fill, "", True),
        (add_arrows, "", True),
        (add_joined_boxes, "", True),
        (add_decoration, "Fake box", False),
    ],
)
def test_drawings_are_flagged_and_decoration_is_not(
    edit: Callable[[Slide], None], text: str, flagged: bool
) -> None:
    page = slide_page(edit)
    assert (page.text, page.has_images) == (text, flagged)


def test_which_pictures_of_a_slide_ocr_reads() -> None:
    presentation = pptx.Presentation(
        BytesIO(
            make_pptx(
                [
                    FakeSlide("Fake title"),
                    FakeSlide("Fake title", picture="Fake code"),
                    FakeSlide("Fake title", picture="Fake code", picture_px=(290, 190)),
                    FakeSlide("Fake title"),
                    FakeSlide("Fake title", picture="Fake code"),
                ]
            )
        )
    )
    for number in (3, 4):
        add_picture_fill(presentation.slides[number])
    output = BytesIO()
    presentation.save(output)

    read = [pictures for _, pictures in look_at_slides(output.getvalue())]

    assert read == ["all", "all", "none", "none", "some"]
