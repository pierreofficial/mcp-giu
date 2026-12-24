"""Which pages of a PDF `read_file` shows (T145). Lines and shapes alone are covered in
`test_extract_pdf.py`, as the extraction uses them too."""

from collections.abc import Callable
from math import sin

import pymupdf
import pytest

from giu_cms_mcp.extract import pdf_visuals
from giu_cms_mcp.extract.pdf_visuals import pdf_levels

type Draw = Callable[[pymupdf.Page], None]


def levels(*pages: Draw) -> list[str]:
    with pymupdf.open() as document:
        for draw in pages:
            page = document.new_page()
            page.insert_text((72, 60), "Fake heading")
            draw(page)
        data = document.tobytes()
    with pymupdf.open(stream=data) as document:
        found = dict(filter(None, pdf_levels(document)))
    return [found[number] for number in sorted(found)]


def picture(draw: Draw, dpi: int = 144) -> pymupdf.Pixmap:
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=200)
        draw(page)
        pixmap: pymupdf.Pixmap = page.get_pixmap(dpi=dpi)
        return pixmap


def plot(page: pymupdf.Page) -> None:
    page.draw_line((30, 10), (30, 180))
    page.draw_line((30, 180), (290, 180))
    page.draw_polyline([(30 + 5 * x, 100 - 60 * sin(x / 6)) for x in range(50)])


def words(page: pymupdf.Page) -> None:
    for row in range(12):
        page.insert_text((10, 15 + 15 * row), "Fake words saved as a picture of text")


def shown(
    pixmap: pymupdf.Pixmap, box: tuple[float, float, float, float] = (72, 100, 372, 300)
) -> Draw:
    return lambda page: page.insert_image(pymupdf.Rect(box), pixmap=pixmap)


def test_a_picture_of_a_plot_is_important_and_one_of_text_is_not() -> None:
    assert levels(shown(picture(plot)), shown(picture(words))) == ["important", "none"]


def test_a_picture_the_template_repeats_is_ignored() -> None:
    logo = shown(picture(plot))

    def slide(page: pymupdf.Page) -> None:
        logo(page)
        shown(picture(plot), (72, 400, 372, 600))(page)

    assert levels(*[logo] * 4, slide) == ["none"] * 4 + ["important"]


def test_a_picture_of_text_too_small_for_ocr_is_listed() -> None:
    code = shown(picture(words, dpi=72))
    read_by_ocr = shown(picture(words))

    def under_text(page: pymupdf.Page) -> None:
        code(page)
        page.insert_text((100, 200), "Fake words of the page")

    def hidden(page: pymupdf.Page) -> None:
        code(page)
        read_by_ocr(page)

    def on_a_background(page: pymupdf.Page) -> None:
        shown(picture(words), (50, 80, 500, 500))(page)
        code(page)

    assert levels(code, read_by_ocr) == ["maybe", "none"]
    assert levels(under_text, hidden) == ["none", "none"]
    assert levels(on_a_background) == ["maybe"]


def test_a_logo_with_text_that_repeats_is_not_listed() -> None:
    logo = shown(picture(words, dpi=72))

    def slide(page: pymupdf.Page) -> None:
        logo(page)
        shown(picture(words, dpi=72), (72, 400, 372, 600))(page)

    assert levels(*[logo] * 4, slide) == ["none"] * 4 + ["maybe"]


@pytest.mark.parametrize("across", [True, False], ids=["stacked", "side by side"])
def test_a_picture_saved_in_strips_is_seen_whole(across: bool) -> None:
    whole = picture(plot)

    def strips(page: pymupdf.Page) -> None:
        for number in range(20):
            if across:
                part = pymupdf.IRect(0, number * 20, whole.width, number * 20 + 20)
            else:
                part = pymupdf.IRect(number * 30, 0, number * 30 + 30, whole.height)
            strip = pymupdf.Pixmap(whole.colorspace, part, False)
            strip.copy(whole, part)
            page.insert_image(pymupdf.Rect(part) / 2 + (72, 100, 72, 100), pixmap=strip)

    assert levels(strips) == ["important"]


def test_a_page_that_draws_more_than_can_be_checked_is_important() -> None:
    def crowded(page: pymupdf.Page) -> None:
        shape = page.new_shape()
        for number in range(1600):
            shape.draw_line((72, 100 + number / 4), (90, 100 + number / 4))
            shape.finish()
        shape.commit()

    assert levels(crowded) == ["important"]


@pytest.mark.parametrize("name", ["read_drawings", "page_pictures", "page_level"])
def test_a_page_that_cannot_be_checked_is_listed(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    works = getattr(pdf_visuals, name)
    calls = 0

    def broken(*args: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IndexError("Fake text of the page")
        return works(*args)

    monkeypatch.setattr(pdf_visuals, name, broken)
    draw = shown(picture(plot))
    assert levels(draw, draw) == ["maybe", "important"]


def test_a_file_that_draws_a_lot_is_decided_in_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pdf_visuals, "MAX_KEPT_PATHS", 1)
    draw = shown(picture(plot))
    assert levels(*[draw] * 4) == ["important"] * 4
