"""Parse the student portal's exam seats page (`ViewExamSeat_m.aspx`, T092).

The seats are one table, `Table2`, nested in the page's `Table1`. Its first row
is the header, written in `td` cells: **Course Name - Season**, **Exam Day**,
**Date**, **Start Time**, **End Time**, **Hall**, **Seat** and **Exam Type**.
Columns are found by header text (`Start` and `End` are accepted too). Every
other row is one exam (docs/engineering/cms-reference.md, "Student portal: exam
seats").

Outside exam periods the portal still shows the table, with only its header
row: that is "no seats published yet", an empty list. A missing `Table2`, a
missing column, or an exam row with the wrong number of cells means the page
changed: `LayoutChanged`.

The portal's cell text is kept as it is. A date also gets an ISO date when it
parses without doubt (T092 Q1): a numeric date whose day and month could be
swapped is settled by the Exam Day column when that names a weekday, and left
without an ISO date otherwise.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "exam seats"
EXAM_SEATS_PATH = "/GIUb/EXTStudent/ViewExamSeat_m.aspx"

_COURSE = "course name - season"
_DAY = "exam day"
_DATE = "date"
_START = "start time"
_END = "end time"
_HALL = "hall"
_SEAT = "seat"
_TYPE = "exam type"
_COLUMNS = (_COURSE, _DAY, _DATE, _START, _END, _HALL, _SEAT, _TYPE)
_ALIASES = {"start": _START, "end": _END}

_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_NUMERIC_DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")
_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_TEXT_DATE_FORMATS = (
    "%d %B %Y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d/%b/%Y",
    "%d-%B-%Y",
    "%B %d %Y",
    "%b %d %Y",
    "%A %d %B %Y",
    "%A %B %d %Y",
    "%a %d %b %Y",
    "%a %b %d %Y",
)
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp]\.?[Mm]\.?)?")


@dataclass(frozen=True)
class ExamSeat:
    """One row of the exam seats table, with the portal's text."""

    course: str
    """The portal's "Course Name - Season" cell, as it shows it."""
    day: str
    date_text: str
    """The date as the portal shows it."""
    iso_date: date | None
    """`date_text` as a date, or `None` when it doesn't parse without doubt."""
    start: str
    end: str
    hall: str
    seat: str
    exam_type: str


def parse_exam_seats(html: str) -> list[ExamSeat]:
    """The published exams, sorted by date then start time (see `sort_key`).

    An empty list when the table has only its header row. Raises
    `LayoutChanged` when the table or a column is missing, or a row doesn't fit.
    """
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", id="Table2")
    if not isinstance(table, Tag):
        raise LayoutChanged(PAGE)
    rows = [row for row in table.find_all("tr") if row.find_parent("table") is table]
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [_header(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(headers.count(column) != 1 for column in _COLUMNS):
        raise LayoutChanged(PAGE)
    column = {name: index for index, name in enumerate(headers)}
    seats = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all(["th", "td"])]
        if not any(cells):
            continue
        if len(cells) != len(headers):
            raise LayoutChanged(PAGE)
        seats.append(_seat(cells, column))
    return sorted(seats, key=sort_key)


def sort_key(seat: ExamSeat) -> tuple[bool, date, str, bool, int, str]:
    """Date, then start time. A date or time that doesn't parse comes after the
    others, in the order of the portal's text."""
    minutes = start_minutes(seat.start)
    return (
        seat.iso_date is None,
        seat.iso_date or date.min,
        "" if seat.iso_date else seat.date_text,
        minutes is None,
        minutes or 0,
        seat.start,
    )


def start_minutes(value: str) -> int | None:
    """Minutes after midnight for `9:00 AM`, `09:00`, `13:30:00` and the like."""
    match = _TIME.search(value)
    if match is None:
        return None
    hour, minute = int(match[1]), int(match[2])
    meridiem = (match[3] or "").replace(".", "").lower()
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def parse_date(value: str, day: str = "") -> date | None:
    """`value` as a date, or `None` when it doesn't parse or could be two dates.

    `day` is the Exam Day cell: when it names a weekday, it settles a numeric
    date whose day and month could be swapped, and a date on another weekday
    is not trusted.
    """
    weekday = _weekday(day)
    candidates = _candidates(value.strip())
    if weekday is not None:
        candidates = {found for found in candidates if found.weekday() == weekday}
    return candidates.pop() if len(candidates) == 1 else None


def _candidates(value: str) -> set[date]:
    if match := _ISO_DATE.fullmatch(value):
        return _dates((int(match[1]), int(match[2]), int(match[3])))
    if match := _NUMERIC_DATE.fullmatch(value):
        first, second, year = int(match[1]), int(match[2]), int(match[3])
        return _dates((year, second, first), (year, first, second))
    words = " ".join(value.replace(",", " ").split())
    found = set()
    for pattern in _TEXT_DATE_FORMATS:
        try:
            found.add(datetime.strptime(words, pattern).date())
        except ValueError:
            continue
    return found


def _dates(*parts: tuple[int, int, int]) -> set[date]:
    found = set()
    for year, month, day in parts:
        try:
            found.add(date(year, month, day))
        except ValueError:
            continue
    return found


def _weekday(day: str) -> int | None:
    word = day.strip().lower()
    for index, name in enumerate(_WEEKDAYS):
        if len(word) >= 3 and name.startswith(word):
            return index
    return None


def _header(cell: Tag) -> str:
    name = text(cell).lower()
    return _ALIASES.get(name, name)


def _seat(cells: list[str], column: dict[str, int]) -> ExamSeat:
    def cell(name: str) -> str:
        return cells[column[name]]

    return ExamSeat(
        course=cell(_COURSE),
        day=cell(_DAY),
        date_text=cell(_DATE),
        iso_date=parse_date(cell(_DATE), cell(_DAY)),
        start=cell(_START),
        end=cell(_END),
        hall=cell(_HALL),
        seat=cell(_SEAT),
        exam_type=cell(_TYPE),
    )
