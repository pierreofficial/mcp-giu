"""Parse the student portal's timetable (`GroupSchedule_m.aspx`, T090).

The timetable is one table, `id="Table1"`. Its first row is the header: an
empty cell, then one cell per period with its name and time ("First Period",
`8:15-9:45`). Then one row per day, `id` `ContentPlaceHolder1_rw{n}`, starting
with the day's name (Saturday to Thursday) and then one cell per period, in
header order. A day with no classes at all is a two-cell row,
`ContentPlaceHolder1_altR{n}`, whose second cell spans the periods and says
"Free". A last row with no day name (Friday) is empty.

A period cell holds a small table per class, one row with three cells: course
name, room, and group with the session type on its last line ("9FAKE T001" /
"Lecture"). A free period has no class row, only a `lblR{r}C{c}` label saying
"Free". Periods are read by position, since only free periods carry a label
(docs/engineering/cms-reference.md#student-portal-timetable-groupschedule_maspx).

A missing table, header or day row, a day name that isn't a weekday, a day row
with the wrong number of cells, or a class row of another shape means the page
changed: `LayoutChanged`.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "portal schedule"
SCHEDULE_PATH = "/GIUb/EXTStudent/GroupSchedule_m.aspx"

WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
"""In `date.weekday()` order."""

_DAY_ROW = re.compile(r"ContentPlaceHolder1_(?:rw|altR)\d+")
_TIME = re.compile(r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}")
_FREE = "free"
_SESSION_TYPES = frozenset({"lecture", "lab", "tutorial"})


@dataclass(frozen=True)
class ScheduledClass:
    """One class in one period of the timetable."""

    period: int
    """1 for the first period of the day."""
    time: str | None
    """The period's time as the portal shows it (`8:15-9:45`), if it shows one."""
    course: str
    """The course name as the portal shows it (the portal shows no course code)."""
    room: str
    group: str
    type: str
    """`Lecture`, `Lab` or `Tutorial` as the portal shows it; empty if missing."""


@dataclass(frozen=True)
class ScheduleDay:
    """One day of the timetable, its classes in period order (none if all free)."""

    day: str
    """The English weekday name, as the portal shows it."""
    classes: tuple[ScheduledClass, ...]


@dataclass(frozen=True)
class Schedule:
    """The weekly timetable, in the portal's day order (Saturday first)."""

    days: tuple[ScheduleDay, ...]

    @property
    def empty(self) -> bool:
        return not any(day.classes for day in self.days)


def parse_schedule(html: str) -> Schedule:
    """The timetable on the page. Raises `LayoutChanged` when its structure differs."""
    soup = BeautifulSoup(html, "lxml")
    grid = soup.find("table", id="Table1")
    if not isinstance(grid, Tag):
        raise LayoutChanged(PAGE)
    rows = _rows(grid)
    if not rows or _DAY_ROW.fullmatch(_id(rows[0])):
        raise LayoutChanged(PAGE)
    times = _period_times(rows[0])
    days = [
        day
        for row in rows[1:]
        if _DAY_ROW.fullmatch(_id(row))
        for day in [_day(row, times)]
        if day is not None
    ]
    if not days:
        raise LayoutChanged(PAGE)
    return Schedule(tuple(days))


def _period_times(header: Tag) -> list[str | None]:
    cells = _cells(header)[1:]
    if not cells or not all("period" in _text(cell).casefold() for cell in cells):
        raise LayoutChanged(PAGE)
    return [
        " ".join(match[0].split()) if (match := _TIME.search(_text(cell))) else None
        for cell in cells
    ]


def _day(row: Tag, times: list[str | None]) -> ScheduleDay | None:
    cells = _cells(row)
    if not cells:
        raise LayoutChanged(PAGE)
    name = _text(cells[0])
    if len(cells) == 2 and cells[1].get("colspan") is not None:
        if _text(cells[1]).casefold() not in ("", _FREE):
            raise LayoutChanged(PAGE)
        classes: list[ScheduledClass] = []
    elif len(cells) == len(times) + 1:
        classes = [
            found
            for period, cell in enumerate(cells[1:], start=1)
            for found in _classes(cell, period, times[period - 1])
        ]
    else:
        raise LayoutChanged(PAGE)
    if not name:
        # The portal's trailing row for Friday has no name and nothing in it.
        if classes:
            raise LayoutChanged(PAGE)
        return None
    day = next((d for d in WEEKDAYS if d.casefold() == name.casefold()), None)
    if day is None:
        raise LayoutChanged(PAGE)
    return ScheduleDay(day, tuple(classes))


def _classes(cell: Tag, period: int, time: str | None) -> list[ScheduledClass]:
    found = []
    for inner in cell.find_all("table"):
        for row in _rows(inner):
            parts = _cells(row)
            if len(parts) == 1 and _text(parts[0]).casefold() in ("", _FREE):
                continue
            if len(parts) != 3:
                raise LayoutChanged(PAGE)
            course, room = _text(parts[0]), _text(parts[1])
            group, kind = _group_and_type(parts[2])
            if not course:
                raise LayoutChanged(PAGE)
            found.append(ScheduledClass(period, time, course, room, group, kind))
    return found


def _group_and_type(cell: Tag) -> tuple[str, str]:
    lines = [" ".join(line.split()) for line in cell.get_text("\n").splitlines()]
    lines = [line for line in lines if line]
    if len(lines) >= 2:
        return " ".join(lines[:-1]), lines[-1]
    words = lines[0].split() if lines else []
    if words and words[-1].casefold() in _SESSION_TYPES:
        return " ".join(words[:-1]), words[-1]
    return " ".join(words), ""


def _rows(table: Tag) -> list[Tag]:
    """`table`'s own rows, not those of tables nested in its cells."""
    return [
        row
        for row in table.find_all("tr")
        if isinstance(row, Tag) and row.find_parent("table") is table
    ]


def _cells(row: Tag) -> list[Tag]:
    return [
        cell
        for cell in row.find_all(["td", "th"], recursive=False)
        if isinstance(cell, Tag)
    ]


def _id(tag: Tag) -> str:
    value = tag.get("id")
    return value if isinstance(value, str) else ""


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ").split())
