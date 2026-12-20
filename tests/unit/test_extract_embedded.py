"""Large embedded images (T074): which ones are OCR'd and how their text is shown, on
generated files."""

import pymupdf
import pytest
from generated_files import (
    FakeImage,
    FakePage,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    text_picture,
)

from giu_cms_mcp.extract.docx import (
    docx_page_pictures,
    extract_docx,
    page_text,
    read_pages,
)
from giu_cms_mcp.extract.embedded import (
    LIMIT_REACHED,
    image_section,
    inline_image_text,
    is_large,
    picture_pixels,
)
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX
from giu_cms_mcp.extract.pdf import extract_pdf, pdf_page_pictures
from giu_cms_mcp.extract.pptx import extract_pptx, open_presentation, slide_pictures

# 450 x 300 points: 27% of an A4 page (595 x 842 points).
QUARTER_PAGE = (72, 100, 522, 400)
# Under 300 x 300 pixels, with the same 3:2 shape as the rectangles it is shown in.
SMALL_PX = (240, 160)


@pytest.mark.parametrize(
    ("width", "height", "share", "large"),
    [
        (300, 300, None, True),
        (299, 300, None, False),
        (300, 299, None, False),
        (4000, 100, 0.1, False),
        (40, 40, 0.25, True),
        (40, 40, 0.24, False),
    ],
)
def test_an_image_is_large_by_its_share_of_the_page_or_its_pixel_size(
    width: int, height: int, share: float | None, large: bool
) -> None:
    assert is_large(width, height, share) is large


def test_large_pdf_images_are_counted_on_pages_with_a_text_layer() -> None:
    data = make_pdf(
        [
            FakePage("Small plain image", image=True),
            FakePage("Small picture", picture="Fake marks", picture_px=SMALL_PX),
            FakePage("Many pixels", picture="Fake marks"),
            FakePage(
                "Most of the page",
                picture="Fake marks",
                picture_px=SMALL_PX,
                picture_rect=QUARTER_PAGE,
            ),
            # T031 OCRs the whole page instead.
            FakePage("Fake scan", scanned=True),
        ]
    )
    assert [page.large_images for page in extract_pdf(data)] == [0, 0, 1, 1, 0]


def test_a_pdf_image_is_read_at_its_own_pixel_size() -> None:
    data = make_pdf([FakePage("Fake lecture", picture="Fake marks")])
    with pymupdf.open(stream=data, filetype="pdf") as document:
        (picture,) = pdf_page_pictures(document, 1)
        pixels = picture.load()
    assert pixels is not None
    assert pixels.shape == (400, 600, 3)


def test_an_inline_pdf_image_is_read_from_the_area_it_covers() -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "Fake lecture")
        (xref,) = page.get_contents()
        # A 2 x 2 grey image drawn over 27% of the page, inside the content stream.
        inline = b"\nq 450 0 0 300 72 342 cm BI /W 2 /H 2 /CS /G /BPC 8 ID \x80\x80\x80\x80 EI Q\n"
        document.update_stream(xref, document.xref_stream(xref) + inline)
        data = document.tobytes()

    (page_info,) = extract_pdf(data)
    assert page_info.large_images == 1
    with pymupdf.open(stream=data, filetype="pdf") as document:
        (picture,) = pdf_page_pictures(document, 1)
        pixels = picture.load()
    assert picture.key is None
    assert pixels is not None
    assert max(pixels.shape[:2]) > 300


def test_large_slide_pictures_are_counted() -> None:
    data = make_pptx(
        [
            FakeSlide("Small plain image", image=True),
            FakeSlide("Small picture", picture="Fake marks", picture_px=SMALL_PX),
            FakeSlide("Many pixels", picture="Fake marks"),
            FakeSlide(
                "Most of the slide",
                picture="Fake marks",
                picture_px=SMALL_PX,
                picture_inches=(6, 4),
            ),
            FakeSlide(texts=["Grouped"], picture="Fake marks", grouped=True),
        ]
    )
    assert [page.large_images for page in extract_pptx(data)] == [0, 0, 1, 1, 1]


def test_the_same_picture_on_two_slides_has_one_key() -> None:
    data = make_pptx(
        [
            FakeSlide("One", picture="Fake marks"),
            FakeSlide("Two", picture="Fake marks"),
        ]
    )
    presentation = open_presentation(data)
    (first,) = slide_pictures(presentation, 1)
    (second,) = slide_pictures(presentation, 2)
    assert first.key == second.key
    pixels = first.load()
    assert pixels is not None
    assert pixels.shape == (400, 600, 3)


def test_word_pictures_are_large_by_their_pixel_size_only() -> None:
    # Shown 3 inches wide, but Word files have no fixed pages to compare with.
    data = make_docx(
        [
            "Fake lab",
            FakeImage(),
            FakeImage("Fake marks", px=SMALL_PX),
            FakeImage("Fake marks"),
        ]
    )
    (page,) = extract_docx(data)
    assert page.large_images == 1
    (picture,) = docx_page_pictures(read_pages(data), 1)
    pixels = picture.load()
    assert pixels is not None
    assert pixels.shape == (400, 600, 3)


def test_word_image_text_is_placed_after_the_block_holding_the_image() -> None:
    data = make_docx(
        [
            "Before the picture",
            FakeImage("Fake marks"),
            "After the picture",
            FakeImage("Other fake marks"),
        ]
    )
    (page,) = read_pages(data)
    assert page_text(page) == "Before the picture\n\nAfter the picture"
    assert page_text(page, ["Read text", None]) == (
        "Before the picture\n\n[Image text]\nRead text\n\nAfter the picture\n\n"
        f"[Image text: not read, {LIMIT_REACHED}]"
    )


def test_image_section_holds_the_read_text_and_notes_the_skipped_images() -> None:
    assert image_section("page 3", ["First", "", None, None]) == (
        "[Image text, page 3]\nFirst\n\n"
        f"[Image text, page 3: 2 images not read, {LIMIT_REACHED}]"
    )
    assert image_section("slide 1", [None]) == (
        f"[Image text, slide 1: 1 image not read, {LIMIT_REACHED}]"
    )
    assert image_section("page 1", ["", ""]) == ""
    assert inline_image_text("") == ""


def test_unreadable_picture_has_no_pixels() -> None:
    assert picture_pixels(b"not a picture") is None


def test_transparent_picture_is_read_on_white() -> None:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), True)
    pixmap.clear_with(0)
    pixmap.set_alpha(bytes(100))
    pixels = picture_pixels(pixmap.tobytes("png"))
    assert pixels is not None
    assert pixels.shape == (10, 10, 3)
    assert (pixels == 255).all()


def test_wide_picture_is_scaled_down_for_ocr() -> None:
    picture = text_picture("Fake marks", (MAX_SIDE_PX * 2, 100))
    pixels = picture_pixels(picture.tobytes("png"))
    assert pixels is not None
    assert pixels.shape == (50, MAX_SIDE_PX, 3)
