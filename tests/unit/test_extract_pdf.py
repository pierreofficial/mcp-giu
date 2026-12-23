"""PDF text extraction and the extractor dispatch, on generated PDFs."""

from collections.abc import Callable
from math import sin

import pymupdf
import pytest
from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract import (
    ExtractError,
    Page,
    UnsupportedFileType,
    extract_file,
    extractor_for,
)
from giu_cms_mcp.extract.pdf import extract_pdf


def test_text_pdf_yields_one_page_per_page_with_its_text() -> None:
    data = make_pdf([FakePage("Fake lecture one"), FakePage("Fake lecture two")])
    assert extract_pdf(data) == [
        Page(page_no=1, text="Fake lecture one"),
        Page(page_no=2, text="Fake lecture two"),
    ]


def test_pages_with_images_are_flagged() -> None:
    data = make_pdf([FakePage("Text only"), FakePage("Diagram below", image=True)])
    assert [page.has_images for page in extract_pdf(data)] == [False, True]


def test_page_with_no_text_layer_needs_ocr() -> None:
    data = make_pdf([FakePage("Typed page"), FakePage("Fake scan", scanned=True)])
    typed, scanned = extract_pdf(data)
    assert (typed.needs_ocr, scanned.needs_ocr) == (False, True)
    assert (scanned.text, scanned.has_images) == ("", True)


def test_blank_page_needs_ocr() -> None:
    # No text layer at all: OCR decides whether there is anything to read (D07).
    (page,) = extract_pdf(make_pdf([FakePage()]))
    assert (page.text, page.has_images, page.needs_ocr) == ("", False, True)


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.7\n%broken"])
def test_unreadable_pdf_raises_a_safe_error(data: bytes) -> None:
    with pytest.raises(ExtractError, match=r"^The file is not a readable PDF\.$"):
        extract_pdf(data)


def test_password_protected_pdf_raises_a_safe_error() -> None:
    data = make_pdf([FakePage("Secret notes")], password="fake-password")
    with pytest.raises(ExtractError) as excinfo:
        extract_pdf(data)
    assert str(excinfo.value) == "The PDF is password-protected."


@pytest.mark.parametrize("ext", ["pdf", "PDF", ".pdf"])
def test_dispatch_by_extension(ext: str) -> None:
    assert extractor_for(ext) is extract_pdf
    assert extract_file(ext, make_pdf([FakePage("Fake")])) == [Page(1, "Fake")]


def test_unsupported_extension_raises_without_quoting_it() -> None:
    with pytest.raises(UnsupportedFileType) as excinfo:
        extractor_for("fake-ext")
    assert "fake-ext" not in str(excinfo.value)


type Draw = Callable[[pymupdf.Page], None]


def drawn_pdf(*pages: Draw) -> bytes:
    with pymupdf.open() as document:
        for draw in pages:
            page = document.new_page()
            page.insert_text((72, 60), "Fake heading")
            draw(page)
        return bytes(document.tobytes())


def pipeline(page: pymupdf.Page) -> None:
    for left in (72, 192, 312):
        page.draw_rect((left, 100, left + 80, 140))
    for left in (152, 272):
        page.draw_line((left, 120), (left + 36, 120))
        page.draw_polyline(
            [(left + 34, 117), (left + 40, 120), (left + 34, 123)],
            fill=(0, 0, 0),
            closePath=True,
        )


def curve(page: pymupdf.Page) -> None:
    page.draw_polyline([(72 + 4 * x, 200 - 40 * sin(x / 5)) for x in range(60)])


def scatter(page: pymupdf.Page) -> None:
    for number in range(40):
        page.draw_circle((80 + 7 * number, 100 + 37 * number % 200), 2, fill=(0, 0, 1))


def bar_chart(page: pymupdf.Page) -> None:
    for number, height in enumerate((40, 90, 60, 120)):
        left = 80 + 40 * number
        page.draw_rect((left, 300 - height, left + 25, 300), fill=(0, 0, 1))


@pytest.mark.parametrize("draw", [pipeline, curve, scatter, bar_chart])
def test_pages_with_a_vector_drawing_are_flagged(draw: Draw) -> None:
    (page,) = extract_pdf(drawn_pdf(draw))
    assert page.has_images


def coloured_table(page: pymupdf.Page) -> None:
    for row in range(5):
        for column in range(4):
            left, top = 72 + 90 * column, 100 + 20 * row
            page.draw_rect((left, top, left + 90, top + 20), fill=(0.8, 0.9, 1))
            page.insert_text((left + 5, top + 14), "Fake cell")


def rounded_boxes(page: pymupdf.Page) -> None:
    for top in (100, 200, 300):
        page.draw_rect((72, top, 400, top + 60), radius=0.2, fill=(0.9, 0.9, 0.9))
        page.insert_text((80, top + 30), "Fake note")


def bullets(page: pymupdf.Page) -> None:
    for number in range(35):
        page.draw_circle((72, 90 + 18 * number), 2, fill=(0, 0, 0))
        page.insert_text((82, 93 + 18 * number), "Fake point")


@pytest.mark.parametrize("draw", [coloured_table, rounded_boxes, bullets])
def test_tables_boxes_and_bullets_are_not_drawings(draw: Draw) -> None:
    (page,) = extract_pdf(drawn_pdf(draw))
    assert not page.has_images


def test_a_shape_repeated_by_the_template_is_not_a_drawing() -> None:
    def template(page: pymupdf.Page) -> None:
        curve(page)

    def template_and_plot(page: pymupdf.Page) -> None:
        curve(page)
        scatter(page)

    pages = extract_pdf(drawn_pdf(*[template] * 4, template_and_plot))
    assert [page.has_images for page in pages] == [False] * 4 + [True]


def formula_pdf(draw: Draw, font: str = "CMMI10") -> bytes:
    """A page whose text is in a font with the name of a LaTeX maths font."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 100), "a = b", fontname="helv")
        draw(page)
        document.xref_set_key(page.get_fonts()[0][0], "BaseFont", f"/{font}")
        return bytes(document.tobytes())


def fraction(page: pymupdf.Page) -> None:
    page.insert_text((110, 93), "x + y")
    page.draw_line((108, 97), (140, 97), width=0.4)
    page.insert_text((118, 108), "2z")


def footnote(page: pymupdf.Page) -> None:
    page.insert_text((72, 693), "The last line of the fake page is long")
    page.draw_line((72, 700), (150, 700), width=0.4)
    page.insert_text((72, 712), "1. A fake footnote that is longer than its rule")


def scripts(page: pymupdf.Page) -> None:
    page.insert_text((110, 96), "2", fontsize=7)
    page.insert_text((120, 103), "i", fontsize=7)


def test_a_page_with_a_fraction_is_flagged_as_a_formula() -> None:
    (page,) = extract_pdf(formula_pdf(fraction))
    assert page.has_formula


def test_a_large_operator_of_an_old_latex_font_is_flagged() -> None:
    (page,) = extract_pdf(
        formula_pdf(lambda page: page.insert_text((110, 100), "X"), font="CMEX10")
    )
    assert page.has_formula


@pytest.mark.parametrize("draw", [footnote, scripts])
def test_rules_and_scripts_are_not_broken_formulas(draw: Draw) -> None:
    (page,) = extract_pdf(formula_pdf(draw))
    assert not page.has_formula


def test_a_fraction_bar_without_a_maths_font_is_not_a_formula() -> None:
    (page,) = extract_pdf(drawn_pdf(fraction))
    assert not page.has_formula
