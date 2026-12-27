"""Embedded images (T074, T164): which ones are OCR'd and how their text is shown, on
generated files."""

import logging
import zipfile
from collections.abc import Callable
from io import BytesIO

import pymupdf
import pytest
from generated_files import (
    ICON_RECT,
    SMALL_RECT,
    FakeImage,
    FakePage,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_zip,
    text_picture,
)

from giu_cms_mcp.extract.base import Page
from giu_cms_mcp.extract.docx import (
    docx_page_pictures,
    extract_docx,
    page_text,
    read_pages,
)
from giu_cms_mcp.extract.embedded import (
    LIMIT_REACHED,
    EmbeddedPicture,
    ShownPicture,
    candidates,
    image_section,
    inline_image_text,
    is_large,
    picture_pixels,
    pictures_to_read,
)
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX, ocr_image
from giu_cms_mcp.extract.pdf import CROWDED_IMAGES, extract_pdf, pdf_page_pictures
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
            FakePage(
                "Icon",
                picture="Fake marks",
                picture_px=SMALL_PX,
                picture_rect=ICON_RECT,
            ),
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
    assert [page.large_images for page in extract_pdf(data)] == [0, 1, 1, 0]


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
            FakeSlide(
                "Icon",
                picture="Fake marks",
                picture_px=SMALL_PX,
                picture_inches=(0.6, 0.4),
            ),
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
    assert [page.large_images for page in extract_pptx(data)] == [0, 1, 1, 1]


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
    data = make_docx(
        [
            "Fake lab",
            FakeImage("Fake marks", px=SMALL_PX, inches=0.6),
            FakeImage("Fake marks", inches=0.6),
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


def shown(*pictures: tuple[str, float] | tuple[str, float, bool]) -> list[ShownPicture]:
    """One page's pictures from `(key, share)`, or `(key, share, True)` for a large
    one."""
    return candidates(
        [
            ShownPicture(index, key, bool(large), share)
            for index, (key, share, *large) in enumerate(pictures)
        ]
    )


@pytest.mark.parametrize(
    ("pages", "read"),
    [
        # A diagram on an inner page is read, an icon is not.
        ([[], shown(("a", 0.013), ("icon", 0.012)), []], [[], [0], []]),
        # The logo of a title or closing page is not read, a real picture there is.
        ([shown(("logo", 0.049)), [], shown(("a", 0.05))], [[], [], [0]]),
        # A picture on three pages is decoration, unless it is large.
        ([[], *[shown(("a", 0.1), ("b", 0.0, True))] * 3, []], [[], *[[1]] * 3, []]),
        ([[], *[shown(("a", 0.1))] * 2, []], [[], [0], [0], []]),
        # Shown twice on a page, it is still on two pages only.
        (
            [[], shown(("a", 0.1), ("a", 0.1)), shown(("a", 0.1)), []],
            [[], [0, 1], [0], []],
        ),
        # A page full of images shows icons or the pieces of one image.
        (
            [[], shown(*[(str(n), 0.04) for n in range(20)], ("b", 0.0, True)), []],
            [[], [20], []],
        ),
    ],
)
def test_a_small_picture_is_read_when_it_looks_like_content(
    pages: list[list[ShownPicture]], read: list[list[int]]
) -> None:
    assert pictures_to_read(pages) == read


def small_pdf() -> bytes:
    small = FakePage(
        "Notation", picture="Fake marks", picture_px=SMALL_PX, picture_rect=SMALL_RECT
    )
    return make_pdf([FakePage("Title"), small, FakePage("End")])


def small_pptx() -> bytes:
    small = FakeSlide(
        "Notation", picture="Fake marks", picture_px=SMALL_PX, picture_inches=(1.5, 1)
    )
    return make_pptx([FakeSlide("Title"), small, FakeSlide("End")])


def small_docx() -> bytes:
    # Each long paragraph fills a page.
    small = FakeImage("Fake marks", px=SMALL_PX, inches=1.5)
    return make_docx(["Title " * 400, "Notation " * 300, small, "End " * 700])


def pdf_pictures(data: bytes, page_no: int) -> list[EmbeddedPicture]:
    return pdf_page_pictures(pymupdf.open(stream=data, filetype="pdf"), page_no)


def pptx_pictures(data: bytes, page_no: int) -> list[EmbeddedPicture]:
    return slide_pictures(open_presentation(data), page_no)


def docx_pictures(data: bytes, page_no: int) -> list[EmbeddedPicture]:
    return docx_page_pictures(read_pages(data), page_no)


@pytest.mark.parametrize(
    ("data", "extract", "pictures"),
    [
        (small_pdf(), extract_pdf, pdf_pictures),
        (small_pptx(), extract_pptx, pptx_pictures),
        (small_docx(), extract_docx, docx_pictures),
    ],
    ids=["pdf", "pptx", "docx"],
)
def test_the_text_of_a_small_picture_is_read(
    data: bytes,
    extract: Callable[[bytes], list[Page]],
    pictures: Callable[[bytes, int], list[EmbeddedPicture]],
) -> None:
    assert [page.large_images for page in extract(data)] == [0, 1, 0]
    assert pictures(data, 1) == []
    (picture,) = pictures(data, 2)
    pixels = picture.load()
    assert pixels is not None
    assert ocr_image(pixels) == "Fake marks"


def test_extraction_and_ocr_choose_the_same_pictures_in_a_crowded_pdf() -> None:
    # The icon pages aren't looked at again once the file is crowded, so in both the
    # picture is on two pages, not on four.
    picture, icon = text_picture("Fake marks", SMALL_PX), text_picture("x", (8, 8))
    with pymupdf.open() as document:
        for number in range(6):
            page = document.new_page()
            page.insert_text((72, 72), "Fake lecture")
            if number in (1, 4):
                page.insert_image(pymupdf.Rect(SMALL_RECT), pixmap=picture)
            else:
                name = page.insert_image((500, 20, 508, 28), pixmap=icon)
                (contents, *_) = page.get_contents()
                assert name
                stream = document.xref_stream(contents)
                document.update_stream(
                    contents,
                    stream + b"\nq 8 0 0 8 9 9 cm /fzImg0 Do Q" * CROWDED_IMAGES,
                )
        data = document.tobytes()
    counts = [page.large_images for page in extract_pdf(data)]
    assert counts == [0, 1, 0, 0, 1, 0]
    with pymupdf.open(stream=data, filetype="pdf") as document:
        listed = [len(pdf_page_pictures(document, number + 1)) for number in range(6)]
    assert listed == counts


def test_a_pdf_picture_with_its_own_alpha_and_a_mask_is_read() -> None:
    data = make_pdf([FakePage("Fake lecture", picture="Fake marks", transparent=True)])
    with pymupdf.open(stream=data, filetype="pdf") as document:
        ((xref, *_),) = document[0].get_images()
        assert pymupdf.Pixmap(document, xref).alpha
        (read,) = pdf_page_pictures(document, 1)
        pixels = read.load()
    assert pixels is not None
    assert ocr_image(pixels) == "Fake marks"


def test_a_picture_that_cannot_be_read_is_logged_without_its_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken() -> None:
        raise ValueError("Fake private name")

    with caplog.at_level(logging.WARNING):
        assert EmbeddedPicture(None, broken).load() is None
        assert EmbeddedPicture(None, lambda: picture_pixels(b"no")).load() is None
    assert [
        (record.message, record.__dict__["error"], record.__dict__["pictures"])
        for record in caplog.records
    ] == [
        ("pictures_not_read", "ValueError", 1),
        ("pictures_not_read", "not decoded", 1),
    ]


def test_a_picture_in_an_unknown_format_is_logged_at_extraction(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for data, extract in (
        (make_pptx([FakeSlide(picture="Fake marks")]), extract_pptx),
        (make_docx([FakeImage("Fake marks")]), extract_docx),
    ):
        caplog.clear()
        (page,) = extract(with_media(data, b"not a picture"))
        assert page.large_images == 0
        (record,) = caplog.records
        assert record.message == "pictures_not_read"


def with_media(data: bytes, picture: bytes) -> bytes:
    """The Office file with `picture` as the bytes of each of its pictures."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return make_zip(
            [
                (name, picture if "/media/" in name else archive.read(name))
                for name in archive.namelist()
            ]
        )
