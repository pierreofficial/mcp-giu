"""`get_exam_seats` (P11 R7, T092).

Reads the student portal's exam seats page, `ViewExamSeat_m.aspx`, and shows
every published exam as one table, sorted by date then start time. Dates are
shown as the portal writes them, plus an ISO date when they parse without doubt
(T092 Q1), so the assistant can say "tomorrow". Outside exam periods the table
is empty: the result says no seats are published yet and that the full exam
timetable is announced on the CMS (P11 Q4).

The parsed seats are cached per user for an hour (T092 Q2); a cached result
says how old it is, and `refresh: true` reads the portal again. Portal failures
become tool errors (`portal_errors`) and are never cached.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.exam_seats import EXAM_SEATS_PATH, ExamSeat, parse_exam_seats
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import compose, heading, portal_errors, table
from giu_cms_mcp.user_context import Cached, UserContext

EXAM_SEATS_KEY = "exam_seats"
EXAM_SEATS_TTL = timedelta(hours=1)
NO_SEATS = (
    "No exam seats are published yet. The portal shows each exam's hall and seat "
    "once they are published for an exam period; the full exam timetable is "
    "announced on the CMS."
)
_HEADERS = ["Date", "Day", "Start", "End", "Course - Season", "Hall", "Seat", "Type"]
_SEATS = TypeAdapter(list[ExamSeat])


def register(server: GiuServer) -> None:
    """Add the exam seats tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_exam_seats(
        ctx: Context[ServerState, Any], refresh: bool = False
    ) -> str:
        """List the student's published exams with hall and seat, from the student portal.

        Use it for "where is my exam tomorrow?", "which hall and seat do I
        have?" or "when is my next exam?". Each row has the exam's date (as
        the portal shows it, with the ISO date YYYY-MM-DD in brackets when it
        parses), day, start and end time, course and season, hall, seat and
        exam type (such as Midterm or Final). Rows are sorted by date, then
        start time.

        Outside exam periods no seats are published; the result says so. The
        full exam timetable for every course isn't on the portal: it is
        announced on the CMS. The result is cached for an hour; a cached
        result says how old it is, and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        seats = await read_exam_seats(user)
        return format_exam_seats(seats.value, cached_age=seats.age)


async def read_exam_seats(user: UserContext) -> Cached[list[ExamSeat]]:
    """The published exams, sorted, cached per user for `EXAM_SEATS_TTL`.

    Raises `ToolError` for portal failures (`portal_errors`).
    """

    async def read() -> list[ExamSeat]:
        response = await user.portal_get(EXAM_SEATS_PATH)
        try:
            return parse_exam_seats(response.text)
        finally:
            response.close()

    with portal_errors():
        return await user.cached(EXAM_SEATS_KEY, EXAM_SEATS_TTL, _SEATS, read)


def format_exam_seats(
    seats: Sequence[ExamSeat], *, cached_age: timedelta | None = None
) -> str:
    """The exams as one table, or the "not published yet" message; see `get_exam_seats`."""
    title = heading("Exam seats")
    if not seats:
        return compose(title, NO_SEATS, cached_age=cached_age)
    return compose(
        title, table(_HEADERS, [_row(seat) for seat in seats]), cached_age=cached_age
    )


def _row(seat: ExamSeat) -> list[str | int]:
    return [
        _date(seat),
        seat.day,
        seat.start,
        seat.end,
        seat.course,
        seat.hall,
        seat.seat,
        seat.exam_type,
    ]


def _date(seat: ExamSeat) -> str:
    if seat.iso_date is None:
        return seat.date_text
    iso = seat.iso_date.isoformat()
    return iso if seat.date_text == iso else f"{seat.date_text} ({iso})"
