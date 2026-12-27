"""Tables of generated PDFs as Markdown tables (T150)."""

from collections.abc import Callable

import pymupdf
import pytest
from generated_files import draw_table, write_cells

from giu_cms_mcp.extract import pdf
from giu_cms_mcp.extract.pdf import extract_pdf

Draw = Callable[[pymupdf.Page], None]

ROWS = [
    ["Drug", "Dose", "Route"],
    ["Fakolol", "5 mg", "oral"],
    ["Mockicin", "250 mg", "a | b"],
]
TABLE = (
    "| Drug | Dose | Route |\n"
    "| --- | --- | --- |\n"
    "| Fakolol | 5 mg | oral |\n"
    "| Mockicin | 250 mg | a \\| b |"
)


def page_text(draw: Draw) -> str:
    document = pymupdf.open()
    draw(document.new_page())
    (page,) = extract_pdf(document.tobytes())
    return page.text


def rule(page: pymupdf.Page, y: float, x0: float = 72, x1: float = 372) -> None:
    page.draw_line((x0, y), (x1, y))


def drug_page(page: pymupdf.Page) -> None:
    page.insert_text((72, 80), "Before the table.")
    draw_table(page, ROWS)
    page.insert_text((72, 200), "After the table.")


def test_a_table_replaces_its_loose_words_in_its_place() -> None:
    assert page_text(drug_page) == f"Before the table.\n\n{TABLE}\n\nAfter the table."


def test_a_table_with_level_lines_only_is_read() -> None:
    def draw(page: pymupdf.Page) -> None:
        write_cells(page, ROWS)
        for y in (100, 120, 160):
            rule(page, y)

    assert page_text(draw) == TABLE


def test_a_label_beside_many_rows_is_on_the_first() -> None:
    def draw(page: pymupdf.Page) -> None:
        write_cells(
            page,
            [["Unit", "Port", "Baud"], ["UART", "A", "9600"], ["", "B", "115200"]],
        )
        for y in (100, 120, 160):
            rule(page, y)
        rule(page, 140, x0=172)
        for x in (72, 172, 272, 372):
            page.draw_line((x, 100), (x, 160))

    assert page_text(draw).splitlines()[2:] == [
        "| UART | A | 9600 |",
        "|  | B | 115200 |",
    ]


def test_a_wrapped_cell_stays_one_cell() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_text((76, 114), "Name")
        page.insert_text((176, 114), "Meaning")
        page.insert_text((76, 134), "R0")
        page.insert_text((176, 134), "Holds the first value")
        page.insert_text((176, 148), "and the returned one")
        page.insert_text((76, 168), "R1")
        page.insert_text((176, 168), "Holds the second")
        for y in (100, 120, 154, 174):
            rule(page, y, x1=302)
        for x in (72, 172, 302):
            page.draw_line((x, 100), (x, 174))

    assert "| R0 | Holds the first value and the returned one |" in page_text(draw)


def test_a_dollar_sign_stays_with_its_number() -> None:
    def draw(page: pymupdf.Page) -> None:
        for y, label, first, second in (
            (114, "", "2025", "2024"),
            (134, "Sales", "120", "110"),
            (154, "Costs", "80", "75"),
            (174, "Profit", "40", "35"),
        ):
            for x, text in ((76, label), (230, first), (330, second)):
                if text:
                    page.insert_text((x, y), text)
            if label in ("Sales", "Profit"):
                page.insert_text((205, y), "$")
                page.insert_text((305, y), "$")
        for y in (100, 120, 180):
            rule(page, y)

    assert page_text(draw).splitlines()[2:] == [
        "| Sales | $ 120 | $ 110 |",
        "| Costs | 80 | 75 |",
        "| Profit | $ 40 | $ 35 |",
    ]


def test_lines_drawn_as_thin_filled_shapes_are_lines() -> None:
    def draw(page: pymupdf.Page) -> None:
        write_cells(page, ROWS)
        for y in (100, 120, 140, 160):
            thin_shape(page, 72, y, 372, y + 0.5)
        for x in (72, 172, 272, 372):
            thin_shape(page, x, 100, x + 0.5, 160)

    assert page_text(draw) == TABLE


def thin_shape(page: pymupdf.Page, x0: float, y0: float, x1: float, y1: float) -> None:
    page.draw_polyline(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], color=None, fill=(0,), closePath=False
    )


def test_rows_far_apart_without_a_line_between_stay_rows() -> None:
    def draw(page: pymupdf.Page) -> None:
        for y, name, brand in (
            (120, "Generic", "Brand"),
            (170, "Fakolol", "Fakor, Fakorin"),
            (220, "Mockicin", "Mocky"),
            (270, "Testamol", "Testa"),
        ):
            page.insert_text((76, y), name)
            page.insert_text((176, y), brand)
        for y in (100, 240, 290):
            rule(page, y, x1=302)
        for x in (72, 172, 302):
            page.draw_line((x, 100), (x, 290))

    assert page_text(draw).splitlines()[2:] == [
        "| Fakolol | Fakor, Fakorin |",
        "| Mockicin | Mocky |",
        "| Testamol | Testa |",
    ]


def text_over_a_border(page: pymupdf.Page) -> None:
    draw_table(
        page, [["One", "Two", "Three"], ["Averyveryverylongsingleword", "", "4"]]
    )


def slide_boxes(page: pymupdf.Page) -> None:
    for x, text in ((72, "Client"), (272, "Server")):
        page.draw_rect((x, 100, x + 100, 140))
        page.insert_text((x + 10, 124), text)
    page.draw_line((172, 120), (272, 120))


def chart(page: pymupdf.Page) -> None:
    for step in range(5):
        rule(page, 100 + 40 * step)
        page.draw_line((72 + 75 * step, 100), (72 + 75 * step, 260))
        page.insert_text((58, 104 + 40 * step), str(4 - step))
        page.insert_text((70 + 75 * step, 274), str(step))
    page.insert_text((110, 130), "Fast")
    page.insert_text((190, 170), "Slow")


def turned_table(page: pymupdf.Page) -> None:
    draw_table(page, [["", "", ""]] * 3)
    for band, row in enumerate(ROWS):
        for column, cell in enumerate(row):
            at = (90 + 100 * column, 118 + 20 * band)
            page.insert_text(at, cell[:2], rotate=90)


def column_outside_the_lines(page: pymupdf.Page) -> None:
    draw_table(page, ROWS)
    for y, value in ((114, "Ratio"), (134, "0.78"), (154, "0.81")):
        page.insert_text((400, y), value)


def title_over_two_columns(page: pymupdf.Page) -> None:
    for y, *cells in (
        (134, "alpha", "1", "2"),
        (154, "beta", "3", "4"),
        (174, "gamma", "5", "6"),
    ):
        for x, cell in zip((76, 200, 260), cells, strict=True):
            page.insert_text((x, y), cell)
    page.insert_text((76, 114), "Name")
    page.insert_text((217, 114), "Upright")
    for y in (100, 120, 180):
        rule(page, y)


def many_values_in_one_cell(page: pymupdf.Page) -> None:
    for y, label, value in ((134, "Alpha", "10"), (148, "Beta", "20")):
        page.insert_text((76, y), label)
        page.insert_text((176, y), value)
    page.insert_text((76, 114), "Name")
    page.insert_text((176, 114), "Value")
    page.insert_text((276, 114), "Total")
    page.insert_text((276, 141), "30")
    for y in (100, 120):
        rule(page, y)
    page.draw_line((72, 154), (372, 154))
    for x in (72, 172, 272, 372):
        page.draw_line((x, 100), (x, 154))


@pytest.mark.parametrize(
    "draw",
    [
        text_over_a_border,
        slide_boxes,
        chart,
        turned_table,
        many_values_in_one_cell,
        column_outside_the_lines,
        title_over_two_columns,
    ],
)
def test_what_may_not_be_a_table_keeps_its_text(draw: Draw) -> None:
    text = page_text(draw)
    assert "| --- |" not in text
    assert text


@pytest.mark.parametrize(
    "draw", [drug_page, many_values_in_one_cell, chart, text_over_a_border]
)
def test_no_word_is_lost_changed_or_repeated(
    draw: Draw, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = page_text(draw)
    monkeypatch.setattr(pdf, "with_tables", lambda *_: None)
    plain = page_text(draw)
    read = text.replace("\\|", "\0").replace("---", "").replace("|", " ")
    assert sorted(read.replace("\0", "|").split()) == sorted(plain.split())


def failing(*_: object) -> str:
    raise ValueError("fake file text")


@pytest.mark.parametrize(
    ("name", "value", "error"),
    [
        ("text_with_tables", failing, "ValueError"),
        ("TABLE_SECONDS", -1, "TimeoutError"),
    ],
)
def test_an_error_or_no_time_left_keeps_the_text(
    name: str,
    value: object,
    error: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(pdf, name, value)
    text = page_text(drug_page)
    assert "|" not in text.replace("a | b", "")
    assert "Fakolol" in text
    (record,) = caplog.records
    assert (record.getMessage(), record.__dict__["error"]) == (
        "pdf_tables_failed",
        error,
    )
    assert "fake file text" not in caplog.text


def test_a_page_without_level_lines_is_not_read_for_tables(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(pdf, "text_with_tables", failing)

    def draw(page: pymupdf.Page) -> None:
        page.insert_text((72, 80), "A heading")
        rule(page, 90)
        page.insert_text((72, 120), "Only text.")

    assert page_text(draw) == "A heading\nOnly text."
    assert caplog.records == []
