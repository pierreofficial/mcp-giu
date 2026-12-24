"""PDF text extraction and the extractor dispatch, on generated PDFs."""

from collections.abc import Callable
from math import sin
from time import perf_counter

import pymupdf
import pytest
from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract import (
    ExtractError,
    Page,
    UnsupportedFileType,
    extract_file,
    extractor_for,
    pdf,
)
from giu_cms_mcp.extract.formulas import has_matrix
from giu_cms_mcp.extract.pdf import (
    MAX_ITEMS,
    MAX_STREAM_BYTES,
    SAFE_CONTENT_BYTES,
    extract_pdf,
)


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


# The hint steps that run on every page with a maths font; the others need a page
# without pictures.
BOTH_PAGES = ("read_drawings", "has_broken_formula")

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


def loop(page: pymupdf.Page) -> None:
    """The wires of a small circuit with a gap in the middle of each upright side."""
    for x in (100, 170):
        page.draw_line((x, 100), (x, 115))
        page.draw_line((x, 138), (x, 153))
    page.draw_line((100, 100), (170, 100))
    page.draw_line((100, 153), (170, 153))


def zigzag_resistors(page: pymupdf.Page) -> None:
    loop(page)
    for x in (100, 170):
        turns = [(x + (4 if i % 2 else -4), 117 + i * 3.8) for i in range(6)]
        page.draw_polyline([(x, 115), *turns, (x, 138)])


def box_resistors(page: pymupdf.Page) -> None:
    loop(page)
    for x in (100, 170):
        page.draw_rect((x - 5, 115, x + 5, 138))


@pytest.mark.parametrize(
    "draw", [pipeline, curve, scatter, bar_chart, zigzag_resistors, box_resistors]
)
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


def lined_table(page: pymupdf.Page) -> None:
    for column in range(5):
        for row in range(5):
            cell = pymupdf.Rect(0, 0, 40, 20) + (100 + column * 40, 100 + row * 20) * 2
            page.draw_rect(cell, color=None, fill=(0.8, 0.9, 1))
            page.draw_line(cell.tl, cell.tr)
            page.draw_line(cell.tl, cell.bl)


def cut_corner_boxes(page: pymupdf.Page) -> None:
    """Boxes over their shadow, drawn as several layers."""
    for top in (100, 300):
        for layer in range(5):
            x0, y0, x1, y1 = 90 + layer, top + layer, 400 - layer, top + 120 - layer
            page.draw_polyline(
                [
                    (x0 + 3, y0),
                    (x1 - 3, y0),
                    (x1, y0 + 3),
                    (x1, y1 - 3),
                    (x1 - 3, y1),
                    (x0 + 3, y1),
                    (x0, y1 - 3),
                    (x0, y0 + 3),
                ],
                closePath=True,
                fill=(0.8, 0.8, 0.8),
            )


@pytest.mark.parametrize(
    "draw", [coloured_table, lined_table, rounded_boxes, cut_corner_boxes, bullets]
)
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


def add_content(page: pymupdf.Page, content: bytes) -> None:
    xref = page.get_contents()[-1]
    page.parent.update_stream(xref, page.parent.xref_stream(xref) + content)


@pytest.mark.parametrize(
    "content",
    [
        b"0 0 m 9 0 l S\n" * (MAX_ITEMS + 1),
        b"0 0 m\n" + b"9 0 l\n" * (MAX_STREAM_BYTES // 6) + b"S\n",
    ],
    ids=["many paths", "one long path"],
)
def test_a_page_that_draws_too_much_gets_the_hint_without_being_kept(
    content: bytes,
) -> None:
    (page,) = extract_pdf(drawn_pdf(lambda page: add_content(page, content)))
    assert (page.text, page.has_images) == ("Fake heading", True)


def test_large_content_is_read_as_usual() -> None:
    def outlined_boxes(page: pymupdf.Page) -> None:
        coloured_table(page)
        add_content(page, b"% padding\n" * (SAFE_CONTENT_BYTES // 10))

    with (
        pymupdf.open(stream=drawn_pdf(outlined_boxes)) as large,
        pymupdf.open(stream=drawn_pdf(coloured_table)) as small,
    ):
        assert pdf.read_drawings(large[0]) == pdf.read_drawings(small[0])


def test_a_slanted_quad_beside_a_line_is_read() -> None:
    """PyMuPDF returns four lines that close as one `qu` item."""
    content = b"100 600 m 160 640 l 220 600 l 160 560 l 100 600 l 300 600 l S\n"
    data = drawn_pdf(lambda page: add_content(page, content))
    with pymupdf.open(stream=data) as document:
        (path,) = document[0].get_cdrawings()
    assert [item[0] for item in path["items"]] == ["qu", "l"]
    (page,) = extract_pdf(data)
    assert (page.text, page.has_images) == ("Fake heading", False)


@pytest.mark.parametrize(
    "name", ["read_drawings", "page_shapes", "has_broken_formula", "drawing_levels"]
)
def test_an_error_in_the_hints_keeps_the_text(
    name: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object) -> None:
        raise IndexError("Fake text of the page")

    data = make_pdf([FakePage("Fake one"), FakePage("Fake two", image=True)])
    with pymupdf.open(stream=data) as document:
        for page in document:
            document.xref_set_key(page.get_fonts()[0][0], "BaseFont", "/CMMI10")
        data = document.tobytes()
    monkeypatch.setattr(pdf, name, broken)
    with caplog.at_level("WARNING", logger=pdf.__name__):
        pages = extract_pdf(data)
    assert [(page.text, page.has_images, page.has_formula) for page in pages] == [
        ("Fake one", False, False),
        ("Fake two", True, False),
    ]
    (record,) = caplog.records
    assert record.getMessage() == "pdf_hints_failed"
    assert record.__dict__["error"] == "IndexError"
    assert record.__dict__["pages"] == (2 if name in BOTH_PAGES else 1)
    assert record.exc_info is None


def test_an_error_in_the_check_for_tiny_pictures_reads_them_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(page: pymupdf.Page) -> bool:
        raise IndexError

    monkeypatch.setattr(pdf, "has_only_tiny_images", broken)
    pages = extract_pdf(drawn_pdf(crowded, small_picture_of_many_pixels))
    assert [(page.has_images, page.large_images) for page in pages] == [
        (True, 0),
        (True, 1),
    ]


def test_looking_for_a_matrix_stays_quick_on_a_long_formula_page() -> None:
    line = {"spans": [{"text": "(x", "font": "CambriaMath"}]}
    started = perf_counter()
    assert not has_matrix([line] * 4000)
    assert perf_counter() - started < 3


def crowded(page: pymupdf.Page, content: bytes = b"") -> None:
    """More tiny pictures than a page needs to count as crowded, then `content`."""
    page.insert_text((72, 40), "Many small pictures")
    tiny = b"q 4 0 0 4 %d %d cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q\n"
    marks = b"".join(tiny % (50 + i % 40 * 6, 300 + i // 40 * 6) for i in range(400))
    xref = page.get_contents()[-1]
    page.parent.update_stream(xref, page.parent.xref_stream(xref) + marks + content)


def small_picture_of_many_pixels(page: pymupdf.Page) -> None:
    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, (0, 0, 320, 320))
    pixmap.clear_with(128)
    page.insert_image((50, 60, 90, 100), pixmap=pixmap)
    crowded(page)


def small_inline_picture_of_many_pixels(page: pymupdf.Page) -> None:
    data = b"80" * (320 * 320) + b">"
    start = b"q 40 0 0 40 50 600 cm BI /W 320 /H 320 /CS /G /BPC 8 /F /AHx ID "
    crowded(page, start + data + b" EI Q\n")


def picture_over_most_of_the_page(page: pymupdf.Page) -> None:
    start = b"q 400 0 0 400 50 300 cm BI /W 1 /H 1 /CS /G /BPC 8 ID "
    crowded(page, start + b"\x80 EI Q\n")


def test_crowded_pages_are_not_decoded_again(monkeypatch: pytest.MonkeyPatch) -> None:
    data = drawn_pdf(crowded, crowded, crowded)
    calls = []
    read = pymupdf.Page.get_image_info

    def counted(page: pymupdf.Page, **options: bool) -> list[dict[str, object]]:
        calls.append(page.number)
        return read(page, **options)

    monkeypatch.setattr(pymupdf.Page, "get_image_info", counted)
    pages = extract_pdf(data)
    assert [(page.has_images, page.large_images) for page in pages] == [(True, 0)] * 3
    assert calls == [0]


@pytest.mark.parametrize(
    "draw",
    [
        small_picture_of_many_pixels,
        small_inline_picture_of_many_pixels,
        picture_over_most_of_the_page,
    ],
)
def test_a_large_picture_on_a_crowded_page_still_counts(draw: Draw) -> None:
    pages = extract_pdf(drawn_pdf(crowded, draw))
    assert [page.large_images for page in pages] == [0, 1]
