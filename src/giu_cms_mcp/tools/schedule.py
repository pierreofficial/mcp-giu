"""`get_my_schedule` (P11 R5, T090): the student's weekly timetable from the portal.

It reads `GroupSchedule_m.aspx` once with the student's portal session and
returns the whole week, one table per day without the free periods, or one day
of it. Days are read in Cairo time: `today`, `tomorrow`, or a weekday name in
English or Arabic. Friday never has classes, so it is answered without asking
the portal. The parsed timetable is cached per user for `SCHEDULE_TTL`
(`refresh: true` reads it again).
"""

import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.portal_schedule import (
    SCHEDULE_PATH,
    WEEKDAYS,
    Schedule,
    ScheduleDay,
    parse_schedule,
)
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import (
    Markdown,
    compose,
    heading,
    portal_errors,
    table,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

SCHEDULE_TTL = timedelta(hours=6)
"""Timetables change rarely mid-semester (T090 Q3)."""
SCHEDULE_KEY = "portal_schedule"
CAIRO = ZoneInfo("Africa/Cairo")
FRIDAY = WEEKDAYS.index("Friday")

_SCHEDULE = TypeAdapter(Schedule)

_ARABIC_WEEKDAYS = {
    "الاثنين": "Monday",
    "الثلاثاء": "Tuesday",
    "الاربعاء": "Wednesday",
    "الخميس": "Thursday",
    "الجمعه": "Friday",
    "السبت": "Saturday",
    "الاحد": "Sunday",
}
"""Keys as `_normalise` leaves them (plain alef, `ه` for `ة`)."""

UNKNOWN_DAY = (
    "That isn't a day this tool knows. Use `today`, `tomorrow`, or a weekday name "
    "in English or Arabic, such as `Tuesday` or `الثلاثاء`; leave `day` out for "
    "the whole week."
)


def _now() -> datetime:
    """The current time. Tests replace it to fix the clock."""
    return datetime.now(UTC)


def register(server: GiuServer) -> None:
    """Add the timetable tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_my_schedule(
        ctx: Context[ServerState, Any],
        day: str | None = None,
        refresh: bool = False,
    ) -> str:
        """Read the student's class timetable from the GIU student portal.

        Leave `day` out for the whole week (Saturday to Thursday), one table
        per day with each class's period, time, course, room, group and type
        (Lecture, Lab or Tutorial); free periods are left out. `day` is
        "today", "tomorrow" (both in Cairo time), or a weekday name in English
        ("Tuesday") or Arabic ("الثلاثاء") for that day only. The portal shows
        course names, not codes.

        The timetable is cached for 6 hours; pass `refresh: true` for a fresh copy.
        """
        weekday, label = _resolve_day(day)
        if weekday == FRIDAY:
            return f"No classes {_on(label, 'Friday')}."
        user = user_context(ctx, refresh=refresh)
        with portal_errors():
            cached = await read_schedule(user)
        return render_schedule(cached, weekday, label)


async def read_schedule(user: UserContext) -> Cached[Schedule]:
    """The student's timetable, cached per user for `SCHEDULE_TTL`."""

    async def read() -> Schedule:
        response = await user.portal_get(SCHEDULE_PATH)
        try:
            return parse_schedule(response.text)
        finally:
            response.close()

    return await user.cached(SCHEDULE_KEY, SCHEDULE_TTL, _SCHEDULE, read)


def render_schedule(
    cached: Cached[Schedule], weekday: int | None, label: str | None
) -> str:
    """The week (`weekday` None) or one day of `cached`'s timetable."""
    schedule = cached.value
    if schedule.empty:
        return compose(
            "Your timetable is empty: the portal shows no classes this semester.",
            cached_age=cached.age,
        )
    if weekday is None:
        blocks: list[str] = [heading("Your weekly timetable")]
        for day in schedule.days:
            blocks.append(heading(day.day, 3))
            blocks.append(_day_table(day) if day.classes else "_No classes._")
        return compose(*blocks, cached_age=cached.age)
    name = WEEKDAYS[weekday]
    found = next((d for d in schedule.days if d.day == name), None)
    if found is None or not found.classes:
        return compose(f"No classes {_on(label, name)}.", cached_age=cached.age)
    title = f"{label.capitalize()}, {name}" if label else name
    return compose(heading(title), _day_table(found), cached_age=cached.age)


def _day_table(day: ScheduleDay) -> Markdown:
    with_time = any(c.time for c in day.classes)
    headers = ["Period", *(["Time"] if with_time else []), "Course", "Room"]
    headers += ["Group", "Type"]
    return table(
        headers,
        [
            [
                c.period,
                *([c.time or ""] if with_time else []),
                c.course,
                c.room,
                c.group,
                c.type,
            ]
            for c in day.classes
        ],
    )


def _on(label: str | None, name: str) -> str:
    return f"{label} ({name})" if label else f"on {name}"


def _resolve_day(day: str | None) -> tuple[int | None, str | None]:
    """`day` as a `date.weekday()` number (None for the whole week), with
    "today" or "tomorrow" when it was given that way."""
    if day is None or not day.strip():
        return None, None
    wanted = _normalise(day)
    today = _now().astimezone(CAIRO).weekday()
    if wanted == "today":
        return today, "today"
    if wanted == "tomorrow":
        return (today + 1) % 7, "tomorrow"
    english = {name.casefold(): i for i, name in enumerate(WEEKDAYS)}
    if wanted in english:
        return english[wanted], None
    if wanted in _ARABIC_WEEKDAYS:
        return WEEKDAYS.index(_ARABIC_WEEKDAYS[wanted]), None
    raise tool_error("not_found", UNKNOWN_DAY)


def _normalise(text: str) -> str:
    """Case-folded, NFKC, without Arabic diacritics or tatweel, with every alef
    form as a plain alef and `ة` as `ه`."""
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    text = "".join(
        ch for ch in text if not ("\u064b" <= ch <= "\u065f" or ch == "\u0640")
    )
    for alef in "أإآٱ":
        text = text.replace(alef, "ا")
    return text.replace("ة", "ه")
