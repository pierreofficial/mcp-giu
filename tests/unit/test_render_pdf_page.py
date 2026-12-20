"""Rendering one PDF page to PNG, on generated files."""

import pymupdf
import pytest
from generated_files import FakePage, make_pdf

from giu_cms_mcp.render.pdf_page import MAX_LONG_SIDE, RenderError, render_pdf_page


def png_size(png: bytes) -> tuple[int, int]:
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    pixmap = pymupdf.Pixmap(png)
    return pixmap.width, pixmap.height


def test_a4_page_is_scaled_to_a_long_side_of_about_1600_px() -> None:
    # A4 at 150 DPI would be about 1240 x 1754 px.
    width, height = png_size(render_pdf_page(make_pdf([FakePage("Fake")]), 1))

    assert MAX_LONG_SIDE - 2 <= height <= MAX_LONG_SIDE
    assert width == pytest.approx(height * 595 / 842, abs=2)


def test_landscape_page_keeps_its_long_side_across() -> None:
    data = make_pdf([FakePage("Fake slide", size=(960, 540))])

    width, height = png_size(render_pdf_page(data, 1))

    assert MAX_LONG_SIDE - 2 <= width <= MAX_LONG_SIDE
    assert height == pytest.approx(width * 540 / 960, abs=2)


def test_small_page_stays_at_150_dpi() -> None:
    # 4 x 3 inches: 600 x 450 px at 150 DPI, not scaled up to 1600.
    data = make_pdf([FakePage("Fake card", size=(288, 216))])

    assert png_size(render_pdf_page(data, 1)) == (600, 450)


def test_only_the_requested_page_is_drawn() -> None:
    data = make_pdf([FakePage("Fake one"), FakePage("Fake two", image=True)])

    first, second = render_pdf_page(data, 1), render_pdf_page(data, 2)

    assert first != second
    assert render_pdf_page(make_pdf([FakePage("Fake two", image=True)]), 1) == second


def test_huge_image_is_refused() -> None:
    data = make_pdf([FakePage("Fake poster", size=(14400, 14400))])

    with pytest.raises(RenderError, match="too large"):
        render_pdf_page(data, 1, max_long_side=30000)


@pytest.mark.parametrize("page_no", [0, 3])
def test_page_out_of_range_is_refused(page_no: int) -> None:
    data = make_pdf([FakePage("Fake one"), FakePage("Fake two")])

    with pytest.raises(RenderError, match="no such page"):
        render_pdf_page(data, page_no)


def test_damaged_and_protected_files_are_refused() -> None:
    with pytest.raises(RenderError, match="not a readable PDF"):
        render_pdf_page(b"not a pdf", 1)
    with pytest.raises(RenderError, match="password-protected"):
        render_pdf_page(make_pdf([FakePage("Fake")], password="fake-pw"), 1)
