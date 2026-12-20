"""PowerPoint text extraction on generated PPTX files."""

import zipfile
from io import BytesIO

import pytest
from generated_files import FakeSlide, make_pptx

from giu_cms_mcp.extract import Page, extract_file, extractor_for
from giu_cms_mcp.extract.base import ExtractError
from giu_cms_mcp.extract.pptx import extract_pptx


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
