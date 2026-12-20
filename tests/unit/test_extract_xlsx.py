"""Excel extraction on generated XLSX files."""

import datetime
import re
import time
import zipfile
from io import BytesIO

import openpyxl
import pytest
from generated_files import FakeSheet, make_docx, make_xlsx

from giu_cms_mcp.extract import Page, extract_file, extractor_for
from giu_cms_mcp.extract.base import ExtractError
from giu_cms_mcp.extract.xlsx import PAGE_CHARS, extract_xlsx


def test_each_sheet_is_a_named_markdown_table() -> None:
    data = make_xlsx(
        [
            FakeSheet("Evaluation slots", [["Group", "Slot"], ["T-1", "09:00"]]),
            FakeSheet("Grades", [["Name", "Quiz 1"], ["Fake Student", 7]]),
        ]
    )
    assert extract_xlsx(data) == [
        Page(
            page_no=1,
            text=(
                "# Sheet: Evaluation slots\n\n"
                "| Group | Slot |\n"
                "| --- | --- |\n"
                "| T-1 | 09:00 |"
            ),
        ),
        Page(
            page_no=2,
            text=(
                "# Sheet: Grades\n\n"
                "| Name | Quiz 1 |\n"
                "| --- | --- |\n"
                "| Fake Student | 7 |"
            ),
        ),
    ]


def test_values_are_written_as_excel_shows_them() -> None:
    data = make_xlsx(
        [
            FakeSheet(
                "Values",
                [
                    ["Kind", "Value"],
                    ["date", datetime.datetime(2026, 12, 20)],
                    ["date and time", datetime.datetime(2026, 12, 20, 14, 30)],
                    ["time", datetime.time(9, 15, 30)],
                    ["integer", 12],
                    ["whole float", 12.0],
                    ["float", 0.1 + 0.2],
                    ["percentage", 0.855],
                    ["boolean", True],
                    ["text", "a | b\nnext line"],
                ],
                formats={"B8": "0%"},
            )
        ]
    )
    (page,) = extract_xlsx(data)
    assert page.text.splitlines()[4:] == [
        "| date | 2026-12-20 |",
        "| date and time | 2026-12-20 14:30 |",
        "| time | 09:15:30 |",
        "| integer | 12 |",
        "| whole float | 12 |",
        "| float | 0.3 |",
        "| percentage | 85.5% |",
        "| boolean | TRUE |",
        "| text | a \\| b next line |",
    ]


def test_merged_cells_repeat_their_value_and_empty_rows_and_columns_are_dropped() -> (
    None
):
    data = make_xlsx(
        [
            FakeSheet(
                "Schedule",
                [
                    [None, None, None, None, None],
                    [None, "Day", "Time", None, "Room"],
                    [None, "Sunday", "09:00", None, "C3.201"],
                    [None, None, "10:00", None, None],
                    [None, None, None, None, None],
                    [None, "Monday", "09:00", None, "C3.202"],
                    [None, None, None, None, None],
                ],
                merged=["B3:B4", "E3:E4"],
            )
        ]
    )
    (page,) = extract_xlsx(data)
    assert page.text == (
        "# Sheet: Schedule\n\n"
        "| Day | Time | Room |\n"
        "| --- | --- | --- |\n"
        "| Sunday | 09:00 | C3.201 |\n"
        "| Sunday | 10:00 | C3.201 |\n"
        "| Monday | 09:00 | C3.202 |"
    )


def test_empty_and_hidden_sheets_are_marked() -> None:
    data = make_xlsx(
        [
            FakeSheet("Blank"),
            FakeSheet("Lookup", [["Code"], ["A"]], hidden=True),
        ]
    )
    assert [page.text for page in extract_xlsx(data)] == [
        "# Sheet: Blank\n\n_(empty sheet)_",
        "# Sheet: Lookup (hidden)\n\n| Code |\n| --- |\n| A |",
    ]


def test_long_sheets_are_split_between_rows_repeating_the_header() -> None:
    rows: list[list[str | int]] = [
        [f"Fake student {number:03}", number] for number in range(300)
    ]
    data = make_xlsx(
        [FakeSheet("Grades", [["Name", "Points"], *rows]), FakeSheet("Next", [["x"]])]
    )
    pages = extract_xlsx(data)
    assert len(pages) > 3
    assert [page.page_no for page in pages] == list(range(1, len(pages) + 1))
    assert pages[0].text.startswith("# Sheet: Grades\n\n| Name | Points |\n| --- |")
    for page in pages[1:-1]:
        assert page.text.startswith(
            "# Sheet: Grades (continued)\n\n| Name | Points |\n| --- |"
        )
    assert pages[-1].text == "# Sheet: Next\n\n| x |\n| --- |"
    assert all(len(page.text) <= PAGE_CHARS for page in pages)
    body = [line for page in pages[:-1] for line in page.text.splitlines()[4:]]
    assert body == [f"| Fake student {number:03} | {number} |" for number in range(300)]


def with_sheet_dimension(data: bytes, ref: str) -> bytes:
    """`data` with the first sheet's stored dimension replaced by `ref`."""
    source = zipfile.ZipFile(BytesIO(data))
    output = BytesIO()
    with source, zipfile.ZipFile(output, "w") as changed:
        for item in source.infolist():
            content = source.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                content = re.sub(
                    rb'<dimension ref="[^"]*"',
                    f'<dimension ref="{ref}"'.encode(),
                    content,
                )
            changed.writestr(item, content)
    return output.getvalue()


def test_a_wrong_stored_dimension_is_ignored() -> None:
    data = with_sheet_dimension(
        make_xlsx([FakeSheet("Fake", [["A", "B"], [1, 2]])]), "A1:XFD1048576"
    )
    start = time.monotonic()
    assert extract_xlsx(data) == [
        Page(1, "# Sheet: Fake\n\n| A | B |\n| --- | --- |\n| 1 | 2 |")
    ]
    assert time.monotonic() - start < 5


def chart_workbook(*, with_data: bool) -> bytes:
    workbook = openpyxl.Workbook()
    data = workbook.active
    assert data is not None
    if with_data:
        data.title = "Data"
        data.append(["Quiz", "Average"])
        data.append(["Quiz 1", 7])
    else:
        workbook.remove(data)
    workbook.create_chartsheet("Chart")
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_chart_sheets_are_skipped() -> None:
    assert extract_xlsx(chart_workbook(with_data=True)) == [
        Page(1, "# Sheet: Data\n\n| Quiz | Average |\n| --- | --- |\n| Quiz 1 | 7 |")
    ]
    assert extract_xlsx(chart_workbook(with_data=False)) == [Page(1, "")]


def damaged_sheet_xml() -> bytes:
    """A real workbook whose sheet XML is cut short."""
    source = zipfile.ZipFile(BytesIO(make_xlsx([FakeSheet("Fake", [["a"]])])))
    output = BytesIO()
    with source, zipfile.ZipFile(output, "w") as damaged:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = data[: len(data) // 2]
            damaged.writestr(item, data)
    return output.getvalue()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not an xlsx",
        make_xlsx([FakeSheet("Fake")])[:100],
        damaged_sheet_xml(),
        make_docx(["Fake"]),
    ],
    ids=["empty", "text", "truncated", "damaged-xml", "docx"],
)
def test_unreadable_xlsx_raises_a_safe_error(data: bytes) -> None:
    with pytest.raises(ExtractError) as excinfo:
        extract_xlsx(data)
    assert str(excinfo.value) == "The file is not a readable Excel file."


def test_password_protected_and_old_xls_files_raise_a_clear_error() -> None:
    # Both are OLE compound files rather than ZIPs.
    ole_file = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
    with pytest.raises(ExtractError) as excinfo:
        extract_xlsx(ole_file)
    assert str(excinfo.value) == (
        "The Excel file is password-protected or in the old .xls format."
    )


@pytest.mark.parametrize("ext", ["xlsx", "XLSX", ".xlsx"])
def test_dispatch_by_extension(ext: str) -> None:
    assert extractor_for(ext) is extract_xlsx
    data = make_xlsx([FakeSheet("Fake", [["a"]])])
    assert extract_file(ext, data) == [Page(1, "# Sheet: Fake\n\n| a |\n| --- |")]
