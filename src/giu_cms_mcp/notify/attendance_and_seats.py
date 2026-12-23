"""The attendance-warning and exam-seat checks (T120, P13 R11 and R12).

Both read one portal page with a plain GET, through the parsers of T091 and
T092, and return `Item`s for the framework (`notify.checks`) to compare:

- **Attendance warnings:** one item per course and level, keyed by the season
  label, the course code and the level. A new warning and a higher level are a
  new key, so each sends one message with the level (R11). A level that goes
  back down finds its key already stored and sends nothing.
- **Exam seats:** one item per exam, keyed by the "Course Name - Season" cell
  and the exam type (with a counter for a second exam of the same type), and
  fingerprinted by its date, start time, hall and seat. A published exam is a
  new key, a moved one a changed fingerprint. All of one check's new and
  changed exams go as one message, one block each with the date, start time,
  hall and seat, changed ones marked "changed" (R12, T120 Q1, T141).

The seats switch to their faster cadence after the first new seat is found for
any student, and back after the quiet window: the round does that for every
category with a faster cadence (`notify.round`, `notify.settings`). A closed
page (the portal's system message) raises `PortalServiceClosed`, which the
round records as `closed` without a message (R21).
"""

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass

from giu_cms_mcp.notify.checks import Check, Item, News, Outgoing, Sessions
from giu_cms_mcp.notify.messages import (
    attendance_warning,
    course_title,
    exam_seats,
    render,
)
from giu_cms_mcp.parsers.attendance_warnings import (
    ATTENDANCE_WARNINGS_PATH,
    AttendanceWarning,
    parse_attendance_warnings,
)
from giu_cms_mcp.parsers.exam_seats import (
    EXAM_SEATS_PATH,
    ExamSeat,
    parse_exam_seats,
    start_minutes,
)
from giu_cms_mcp.store.notifications import Category, Upstream

_SEASON_SUFFIX = re.compile(r"\s+-\s+[^-]*\b\d{4}\b[^-]*$")
"""The " - Winter 2026" end of the seats page's "Course Name - Season" cell."""


async def _read(sessions: Sessions, path: str) -> str:
    client = await sessions.portal()
    response = await asyncio.to_thread(client.get, path)
    try:
        return response.text
    finally:
        response.close()


@dataclass
class AttendanceWarningsCheck:
    """R11: a new attendance warning or a higher level, every hour."""

    category: str = Category.ATTENDANCE_WARNINGS
    upstream: Upstream = Upstream.PORTAL

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        html = await _read(sessions, ATTENDANCE_WARNINGS_PATH)
        return [warning_item(warning) for warning in parse_attendance_warnings(html)]


def warning_item(warning: AttendanceWarning) -> Item:
    course = course_title(warning.name, warning.code)
    return Item(
        key=(warning.settings_title, warning.code, str(warning.level)),
        seen=(),
        message=attendance_warning(course, warning.level),
        course=course,
        label=render("attendance_line", level=warning.level),
    )


@dataclass
class ExamSeatsCheck:
    """R12: exam seats published or changed, every hour or 15 minutes."""

    category: str = Category.EXAM_SEATS
    upstream: Upstream = Upstream.PORTAL

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        html = await _read(sessions, EXAM_SEATS_PATH)
        return seat_items(parse_exam_seats(html))

    def group(self, news: Sequence[News]) -> list[Outgoing]:
        """One message for all of a check's new and changed exams."""
        if not news:
            return []
        exams = [(item.message, item.changed) for item in news]
        return [Outgoing(exam_seats(exams), tuple(news))]


def seat_items(seats: Sequence[ExamSeat]) -> list[Item]:
    """One item per exam. A second exam with the same course and type (in the
    parser's date order) gets its own key."""
    counts: dict[tuple[str, str], int] = {}
    items = []
    for seat in seats:
        exam = (seat.course, seat.exam_type)
        number = counts.get(exam, 0)
        counts[exam] = number + 1
        items.append(
            Item(
                key=(seat.course, seat.exam_type, str(number)),
                seen=(seat.date_text, seat.start, seat.hall, seat.seat),
                message=seat_block(seat),
                course=course_name(seat.course),
                label=render("exam_seat_line", exam=_exam(seat)),
            )
        )
    return items


def seat_block(seat: ExamSeat) -> str:
    """The exam's course, type, date and time, hall and seat, one line each (R12).
    The page gives the course's name only, no code."""
    return render(
        "exam_seat",
        course=course_name(seat.course),
        exam=_exam(seat),
        date=_date(seat),
        time=_time(seat.start),
        hall=_hall(seat.hall),
        seat=seat.seat or "not given",
    )


def _exam(seat: ExamSeat) -> str:
    return seat.exam_type.strip() or "Exam"


def course_name(cell: str) -> str:
    """The course of a "Course Name - Season" cell, without the season."""
    return _SEASON_SUFFIX.sub("", cell).strip() or cell


def _date(seat: ExamSeat) -> str:
    if seat.iso_date is None:
        return seat.date_text or "date not given"
    day = seat.iso_date
    return f"{day:%a} {day.day} {day:%b}"


def _time(start: str) -> str:
    minutes = start_minutes(start)
    if minutes is None:
        return start or "time not given"
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _hall(hall: str) -> str:
    """'Hall B1' and 'Lab C7.02' as they are; a bare 'B3' as 'hall B3'."""
    if not hall:
        return "hall not given"
    return hall if " " in hall.strip() else f"hall {hall.strip()}"


def attendance_and_seat_checks() -> dict[str, Check]:
    return {
        Category.ATTENDANCE_WARNINGS: AttendanceWarningsCheck(),
        Category.EXAM_SEATS: ExamSeatsCheck(),
    }
