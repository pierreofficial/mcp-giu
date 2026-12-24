"""`get_transcript` (T099, P11 R9 and R14, D16): one study year's transcript and GPA.

A grade tool: it runs `grade_access_on` first and, with access off, returns
`GRADE_ACCESS_OFF` without any portal or cache read (T093).

It reads `Transcript_m.aspx` and chooses a study year in its dropdown with the
read-only postback of T096 (a GET, then one POST). The default is the latest
year in the dropdown; `year` picks another (T099 Q1); there is no "all years"
mode, since each year costs one more postback. The courses, grades, credit
hours and every GPA the page shows (Q2) come from `parsers.transcript`, whose
result layout is a placeholder until the live re-check (see that module).

While staff evaluations are pending the portal disables the dropdown: nothing
is posted, and the reply says the transcript unlocks once they are done and
lists the pending evaluations (`tools.evaluations`). Results are cached per user
and year for `GRADES_TTL` under a `grades:` key (so turning grade access off
deletes them); a locked transcript or an error is never cached. `refresh: true`
reads the portal again.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.transcript import (
    PAGE,
    STUDY_YEAR_TARGET,
    Gpa,
    TranscriptCourse,
    find_year,
    latest_year,
    normalize_year,
    parse_transcript,
    study_years,
)
from giu_cms_mcp.portal.client import (
    TRANSCRIPT_PATH,
    PortalSelectionError,
    PortalSelectionLocked,
)
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.grade_access import GRADES_KEY_PREFIX, GRADES_TTL
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.evaluations import (
    format_pending_evaluations,
    read_pending_evaluations,
)
from giu_cms_mcp.tools.grades import GRADE_ACCESS_OFF, grade_access_on
from giu_cms_mcp.tools.output import (
    Markdown,
    code,
    compose,
    escape_markdown,
    heading,
    portal_errors,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

TRANSCRIPT_KEY_PREFIX = f"{GRADES_KEY_PREFIX}transcript:"
"""Then the year asked for (`normalize_year`), or `latest` for the default."""
TRANSCRIPT_LOCKED = (
    "The transcript is locked on the student portal until the pending staff "
    "evaluations are done. It unlocks once the student has done them on the portal."
)
NO_STUDY_YEARS = "The transcript doesn't list any study year yet."
NO_COURSES = "No courses are recorded for this study year."
NO_GPA = "The portal doesn't show a GPA for this study year."
_PENDING_UNREADABLE = (
    "The pending evaluations couldn't be read just now; "
    f"{code(tool_call('get_pending_evaluations'))} lists them."
)


@dataclass(frozen=True)
class Transcript:
    """One study year of the transcript, and the years the dropdown offers."""

    year: str
    """The year's label, `YYYY-YYYY`."""
    years: tuple[str, ...]
    """Every study year in the dropdown, in the portal's order."""
    courses: tuple[TranscriptCourse, ...]
    gpas: tuple[Gpa, ...]


_TRANSCRIPT = TypeAdapter(Transcript)


def register(server: GiuServer) -> None:
    """Add `get_transcript` to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_transcript(
        ctx: Context[ServerState, Any], year: str | None = None, refresh: bool = False
    ) -> str:
        """Show the student's transcript for one study year: each course with
        its grade and credit hours, and the GPA when the portal shows it, from
        the GIU student portal.

        year is a study year like "2024-2025"; without it, the latest study
        year is shown, and the reply lists the other years. The portal locks
        the transcript until the student's pending staff evaluations are done;
        then the reply says so and lists them. Grades are only read if the
        student turned grade access on when they connected; otherwise the reply
        says how to turn it on, and nothing is read. Results are cached for 30
        minutes; a cached result says how old it is, and refresh: true reads
        the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        if not await grade_access_on(ctx, user):
            return GRADE_ACCESS_OFF
        with portal_errors():
            try:
                result = await read_transcript(user, year)
            except PortalSelectionLocked:
                return await _locked(user)
            except PortalSelectionError as error:
                return _not_offered(year, error.options)
        return format_transcript(result.value, cached_age=result.age)


async def read_transcript(user: UserContext, year: str | None) -> Cached[Transcript]:
    """The transcript of `year` (None: the latest), cached per user and year.

    Call only with grade access on. Raises the portal's errors as they are, for
    `portal_errors`: `PortalSelectionLocked` while the transcript is locked and
    `PortalSelectionError` when the year isn't offered (nothing is posted
    then); errors are not cached.
    """
    key = TRANSCRIPT_KEY_PREFIX + ("latest" if year is None else normalize_year(year))

    async def read() -> Transcript:
        chosen: list[Option] = []
        years: list[str] = []

        def choose(options: Sequence[Option]) -> str | None:
            # Called again if the student signs in again meanwhile (T143).
            chosen.clear()
            years[:] = [option.text for option in study_years(options)]
            option = latest_year(options) if year is None else find_year(options, year)
            if option is None:
                return None
            chosen.append(option)
            return option.value

        response = await user.portal_select(
            TRANSCRIPT_PATH, (STUDY_YEAR_TARGET, choose)
        )
        try:
            html = response.text
        finally:
            response.close()
        if len(chosen) != 1:
            raise LayoutChanged(PAGE)
        page = parse_transcript(html, year_value=chosen[0].value)
        return Transcript(chosen[0].text, tuple(years), page.courses, page.gpas)

    return await user.cached(key, GRADES_TTL, _TRANSCRIPT, read)


async def _locked(user: UserContext) -> str:
    """The locked transcript's reply: why, and the pending evaluations (T094)."""
    title = heading("Transcript")
    try:
        evaluations = await read_pending_evaluations(user)
    except ToolError:
        return compose(title, TRANSCRIPT_LOCKED, _PENDING_UNREADABLE)
    return compose(
        title,
        TRANSCRIPT_LOCKED,
        format_pending_evaluations(evaluations.value, cached_age=evaluations.age),
    )


def _not_offered(year: str | None, options: Sequence[Option]) -> str:
    """No study year to show: none listed (a result), or not the one asked (`not_found`)."""
    years = [option.text for option in study_years(options)]
    if not years:
        return compose(heading("Transcript"), NO_STUDY_YEARS)
    asked = escape_markdown(year or "")
    raise tool_error(
        "not_found",
        f"The transcript has no study year {asked}. Its study years are: "
        f"{escape_markdown(', '.join(years))}.",
    )


def format_transcript(
    transcript: Transcript, *, cached_age: timedelta | None = None
) -> str:
    """The year's courses as a table, then its GPAs and the other years."""
    title = heading(f"Transcript {transcript.year}")
    if transcript.courses:
        courses = table(
            ["Course", "Grade", "Credit hours"],
            [
                (c.course, c.grade or "not published yet", c.credit_hours)
                for c in transcript.courses
            ],
        )
    else:
        courses = Markdown(NO_COURSES)
    gpas = (
        "\n".join(
            f"- {escape_markdown(gpa.label)}: {escape_markdown(gpa.value)}"
            for gpa in transcript.gpas
        )
        if transcript.gpas
        else NO_GPA
    )
    others = [year for year in transcript.years if year != transcript.year]
    other_years = ""
    if others:
        call = code(tool_call("get_transcript", year=others[-1]))
        other_years = (
            f"Other study years: {escape_markdown(', '.join(others))}. "
            f"To see one: {call}."
        )
    return compose(title, courses, gpas, other_years, cached_age=cached_age)
