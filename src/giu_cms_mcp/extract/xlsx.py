"""Excel sheets as Markdown tables with openpyxl (D07).

The workbook is read in read-only mode with the values Excel cached when the file was
last saved (`data_only`), so formulas give their results; a formula that was never
calculated (a file written by a script, not by Excel) reads as an empty cell.

Each worksheet, in workbook order and hidden ones included (marked `(hidden)`), starts
a new page under a `# Sheet: <name>` heading and holds one Markdown table whose header
is the sheet's first non-empty row. Empty rows and columns are dropped, a merged
cell's value is repeated in every cell it covers (as for Word tables), dates are
written as `YYYY-MM-DD` (plus the time when there is one), numbers with up to 15
significant digits as Excel shows them, and cells formatted as percentages with `%`.
A sheet longer than about `PAGE_CHARS` characters is split between rows into several
pages, each repeating the header row under `# Sheet: <name> (continued)`. The split
depends only on the file, so page `n` is the same in `read_file`, search hits and
`view_page`. Chart sheets and pictures are not read.
"""

import datetime
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import NamedTuple
from xml.etree.ElementTree import iterparse
from zipfile import BadZipFile, ZipFile

from openpyxl.reader.excel import ExcelReader
from openpyxl.utils.cell import range_boundaries
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.markdown import cell_text, markdown_row, markdown_table

# About one printed page of text, as for Word files.
PAGE_CHARS = 3000

UNREADABLE = "The file is not a readable Excel file."
# Password-protected Office files and old binary .xls files are OLE compound files.
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OLE_FILE = "The Excel file is password-protected or in the old .xls format."

EMPTY_SHEET = "_(empty sheet)_"
MERGE_CELL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}mergeCell"

Grid = list[list[str]]


class Range(NamedTuple):
    """A merged range, 1-based and inclusive as in Excel."""

    min_col: int
    min_row: int
    max_col: int
    max_row: int


class WorksheetReader(ExcelReader):
    """openpyxl's reader without chart sheets: they are not extracted, and openpyxl
    fails on a chart sheet without a drawing."""

    def read_chartsheet(self, sheet: object, rel: object) -> None:
        pass


@dataclass(frozen=True)
class Sheet:
    name: str
    hidden: bool
    rows: Grid


def extract_xlsx(data: bytes) -> list[Page]:
    sheets = read_sheets(data)
    texts = [text for sheet in sheets for text in sheet_pages(sheet)]
    return [
        Page(page_no=number, text=clean_text(text))
        for number, text in enumerate(texts or [""], start=1)
    ]


def read_sheets(data: bytes) -> list[Sheet]:
    if data.startswith(OLE_SIGNATURE):
        raise ExtractError(OLE_FILE)
    try:
        reader = WorksheetReader(BytesIO(data), read_only=True, data_only=True)
        try:
            reader.read()
            paths = {
                sheet.name: rel.target for sheet, rel in reader.parser.find_sheets()
            }
            return [
                Sheet(
                    name=worksheet.title,
                    hidden=worksheet.sheet_state != "visible",
                    rows=sheet_rows(
                        worksheet, merged_ranges(reader.archive, paths[worksheet.title])
                    ),
                )
                for worksheet in reader.wb.worksheets
                if isinstance(worksheet, ReadOnlyWorksheet)
            ]
        finally:
            reader.archive.close()
    except (
        BadZipFile,
        EOFError,
        KeyError,
        OSError,
        SyntaxError,
        TypeError,
        ValueError,
        zlib.error,
    ):
        # Not a ZIP, a ZIP without a workbook (another Office file), or damaged parts
        # (openpyxl wraps invalid XML in a ValueError; XML parse errors are
        # SyntaxErrors).
        raise ExtractError(UNREADABLE) from None


def merged_ranges(archive: ZipFile, path: str) -> list[Range]:
    """The sheet's merged ranges. Read-only worksheets don't parse them, so they are
    read from the sheet's XML."""
    ranges = []
    with archive.open(path) as source:
        for _, element in iterparse(source):
            if element.tag == MERGE_CELL:
                min_col, min_row, max_col, max_row = range_boundaries(
                    element.get("ref", "")
                )
                if min_col and min_row and max_col and max_row:
                    ranges.append(Range(min_col, min_row, max_col, max_row))
            element.clear()
    return ranges


def sheet_rows(worksheet: ReadOnlyWorksheet, merges: Sequence[Range]) -> Grid:
    """The sheet's cell texts, merged cells filled, without empty rows or columns."""
    # The stored dimensions can claim far more rows and columns than the sheet has;
    # without them only the cells actually present are read.
    worksheet.reset_dimensions()
    grid = [
        [format_value(cell.value, cell.number_format) for cell in row]
        # The stubs type `iter_rows` for `Worksheet` only.
        for row in worksheet.iter_rows()  # type: ignore[misc]
    ]
    fill_merged(grid, merges)
    rows = [row for row in grid if any(row)]
    width = max((len(row) for row in rows), default=0)
    rows = [row + [""] * (width - len(row)) for row in rows]
    columns = [index for index in range(width) if any(row[index] for row in rows)]
    return [[row[index] for index in columns] for row in rows]


def format_value(value: object, number_format: str | None = "General") -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime.datetime):
        if value.time() == datetime.time():
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec=time_precision(value.time()))
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, datetime.time):
        return value.isoformat(timespec=time_precision(value))
    if isinstance(value, int | float):
        if "%" in (number_format or ""):
            return f"{value * 100:.15g}%"
        # Excel shows at most 15 significant digits.
        return f"{value:.15g}"
    return str(value)


def time_precision(value: datetime.time) -> str:
    return "minutes" if value.second == 0 and value.microsecond == 0 else "seconds"


def fill_merged(grid: Grid, merges: Sequence[Range]) -> None:
    """Repeat each merged range's top-left value in its other cells, within the cells
    read (a range may cover whole rows or columns)."""
    width = max((len(row) for row in grid), default=0)
    for merge in merges:
        top = merge.min_row - 1
        if top >= len(grid) or merge.min_col > len(grid[top]):
            continue
        value = grid[top][merge.min_col - 1]
        end = min(merge.max_col, width)
        for row in grid[top : merge.max_row] if value else []:
            row.extend([""] * (end - len(row)))
            row[merge.min_col - 1 : end] = [value] * (end - merge.min_col + 1)


def sheet_pages(sheet: Sheet) -> Iterator[str]:
    name = sheet.name + (" (hidden)" if sheet.hidden else "")
    heading = f"# Sheet: {name}"
    if not sheet.rows:
        yield f"{heading}\n\n{EMPTY_SHEET}"
        return
    header, body = sheet.rows[0], sheet.rows[1:]
    head = markdown_table([header])
    lines = [markdown_row([cell_text(text) for text in row]) for row in body]
    page: list[str] = []
    size = len(heading) + len(head) + 3
    for line in lines:
        # A row longer than a page stays whole on its own page.
        if page and size + len(line) + 1 > PAGE_CHARS:
            yield "\n".join([heading, "", head, *page])
            heading = f"# Sheet: {name} (continued)"
            page, size = [], len(heading) + len(head) + 3
        page.append(line)
        size += len(line) + 1
    yield "\n".join([heading, "", head, *page])
