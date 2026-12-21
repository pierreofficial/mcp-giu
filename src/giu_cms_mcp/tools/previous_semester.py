"""`get_previous_semester_grades` (T100, P11 R9, R14, user story 7).

Reads `CheckGradePreviousSemester_m.aspx` with the two chained dropdown
postbacks T096 allows: the season, then the course (D16 option C). The
student writes `season` and `course` as the page's dropdowns show them; they
are matched against the dropdowns' options in the client, before anything is
posted (T100 Q2), in the order of the design system's course arguments: exact
text, exact code, exact name, then a case-insensitive partial match.
No match is `not_found` and lists what the page offers; several are
`ambiguous` and list the matches; nothing is guessed.

- With `course`: GET, season postback, course postback (3 requests); returns the
  course's grade table.
- Without `course`: GET and season postback (2 requests); lists the season's
  courses and their midterm percentages, so the student can pick one.

Like every grade tool, it checks grade access first (`tools.grades`) and reads
neither the portal nor the cache while access is off. Results are cached per
user, season and course (the arguments, normalised) for `GRADES_TTL` under a
`GRADES_KEY_PREFIX` key, which turning access off deletes; `refresh: true`
reads the portal again.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.course_grades import COLUMNS, GradeItem
from giu_cms_mcp.parsers.midterm_results import MidtermResult
from giu_cms_mcp.parsers.previous_semester import (
    COURSE_TARGET,
    PREVIOUS_SEMESTER_PATH,
    SEASON_TARGET,
    parse_course_grades,
    parse_season_page,
)
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.grade_access import GRADES_KEY_PREFIX, GRADES_TTL
from giu_cms_mcp.tools.annotations import READ_ONLY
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

TOOL = "get_previous_semester_grades"
PREVIOUS_SEMESTER_KEY = f"{GRADES_KEY_PREFIX}previous-semester"
NO_COURSES = "The portal lists no courses for this season."
NO_GRADES = "No grades are published for this course."
_MAX_ARGUMENT = 100
_WORD = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class PreviousSemesterGrades:
    """What the tool shows, as cached: the chosen season and course (labels as the
    portal shows them) and what the page listed for them."""

    season: str
    course: str | None
    """None: no course was asked for, so `courses` and `midterms` are filled."""
    courses: list[str] = field(default_factory=list)
    midterms: list[MidtermResult] = field(default_factory=list)
    items: list[GradeItem] = field(default_factory=list)


_RESULT = TypeAdapter(PreviousSemesterGrades)


class _Unmatched(Exception):
    """A season or course argument that matches no option, or several.

    Raised by a chooser inside the portal client, so nothing is posted for it.
    """

    def __init__(
        self,
        what: str,
        query: str,
        offered: Sequence[Option],
        matches: Sequence[Option],
        season: str | None = None,
    ) -> None:
        self.what = what
        self.query = query
        self.offered = tuple(offered)
        self.matches = tuple(matches)
        self.season = season
        super().__init__(what)


def register(server: GiuServer) -> None:
    """Add `get_previous_semester_grades` to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_previous_semester_grades(
        ctx: Context[ServerState, Any],
        season: str,
        course: str | None = None,
        refresh: bool = False,
    ) -> str:
        """Show the student's grades from a past semester, from the GIU student
        portal's previous-semester grades page.

        season is the semester as the portal names it, such as "Winter 2025"
        (part of the name is enough if only one season matches). With course
        (a course code or part of its name, as the portal lists it), returns
        that course's graded items (quizzes, assignments) with their grades.
        Without course, lists the season's courses with their midterm
        percentages, to pick a course from. An unknown season or course
        returns the ones the portal offers.

        Grades are only read if the student turned grade access on when they
        connected; otherwise the reply says how to turn it on, and nothing is
        read. Results are cached for 30 minutes; a cached result says how old
        it is, and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        if not await grade_access_on(ctx, user):
            return GRADE_ACCESS_OFF
        season_query = _argument("season", season)
        course_query = None if course is None else _argument("course", course)
        try:
            with portal_errors():
                result = await read_previous_semester(user, season_query, course_query)
        except _Unmatched as unmatched:
            raise _unmatched_error(unmatched) from None
        return format_previous_semester(result.value, cached_age=result.age)


async def read_previous_semester(
    user: UserContext, season: str, course: str | None
) -> Cached[PreviousSemesterGrades]:
    """The season (and course) chosen on the previous-semester page, parsed, cached
    per user and argument for `GRADES_TTL`.

    Call only with grade access on. Raises `_Unmatched` when an argument doesn't
    pick exactly one option, and the portal's errors as they are, for
    `portal_errors`; errors are not cached.
    """
    chosen: dict[str, Option] = {}

    def choose_season(options: Sequence[Option]) -> str:
        chosen["season"] = _match("season", season, options)
        return chosen["season"].value

    def choose_course(options: Sequence[Option]) -> str:
        chosen["course"] = _match(
            "course", course or "", options, season=chosen["season"].text
        )
        return chosen["course"].value

    async def read() -> PreviousSemesterGrades:
        if course is None:
            response = await user.portal_select(
                PREVIOUS_SEMESTER_PATH, (SEASON_TARGET, choose_season)
            )
        else:
            response = await user.portal_select(
                PREVIOUS_SEMESTER_PATH,
                (SEASON_TARGET, choose_season),
                (COURSE_TARGET, choose_course),
            )
        try:
            html = response.text
        finally:
            response.close()
        picked_season = chosen["season"]
        if course is None:
            page = parse_season_page(html, picked_season.value)
            return PreviousSemesterGrades(
                picked_season.text, None, page.courses, page.midterms
            )
        picked_course = chosen["course"]
        items = parse_course_grades(html, picked_course.value)
        return PreviousSemesterGrades(
            picked_season.text, picked_course.text, items=items
        )

    return await user.cached(_key(season, course), GRADES_TTL, _RESULT, read)


def format_previous_semester(
    result: PreviousSemesterGrades, *, cached_age: timedelta | None = None
) -> str:
    """A course's grade table, or the season's courses and midterms."""
    if result.course is not None:
        title = heading(f"Grades: {result.course} ({result.season})")
        if not result.items:
            return compose(title, NO_GRADES, cached_age=cached_age)
        rows = [
            (item.kind, item.element, item.grade, item.staff) for item in result.items
        ]
        grades = table(COLUMNS, rows)
        return compose(title, grades, cached_age=cached_age)

    title = heading(f"Previous semester: {result.season}")
    if not result.courses:
        return compose(title, NO_COURSES, cached_age=cached_age)
    courses = "Courses:\n" + "\n".join(
        f"- {escape_markdown(course)}" for course in result.courses
    )
    midterms = ""
    if result.midterms:
        midterms = (
            heading("Midterm results", 3)
            + "\n\n"
            + "\n".join(
                f"- {escape_markdown(m.course)}: {_percentage(m.percentage)}"
                for m in result.midterms
            )
        )
    example = code(tool_call(TOOL, season=result.season, course=result.courses[0]))
    hint = f"For a course's grades, call {example} with the course you want."
    return compose(title, courses, midterms, hint, cached_age=cached_age)


def _argument(what: str, value: str) -> str:
    """The argument with whitespace collapsed; `not_found` when empty or too long."""
    query = " ".join(value.split())
    if not query or len(query) > _MAX_ARGUMENT or not _words(query):
        raise tool_error(
            "not_found",
            f"{what} must be the {what} as the student portal names it, such as "
            + ("Winter 2025." if what == "season" else "a course code or name."),
        )
    return query


def _key(season: str, course: str | None) -> str:
    """Per user (the cache's own key column), season and course, normalised."""
    key = f"{PREVIOUS_SEMESTER_KEY}:{_words(season)}"
    return key if course is None else f"{key}:{_words(course)}"


def _match(
    what: str, query: str, options: Sequence[Option], *, season: str | None = None
) -> Option:
    """The one option `query` names, in the order of the design system's course
    arguments: the whole text, then (courses, shown as `CODE.Name`) the code,
    then the name, each exact; then any part of the text.

    Exact means equal once case, punctuation and spacing are ignored (the code:
    letters and digits only). The first step that matches anything decides, so
    `Fake History` picks that course and not also `Fake History of Art`. Raises
    `_Unmatched` for no match or several. Options with an empty value (the
    "Choose ..." line) are never matched.
    """
    offered = [option for option in options if option.value.strip()]
    words = _words(query)
    compact = words.replace(" ", "")
    found: list[Option] = []
    tests: tuple[Callable[[Option], bool], ...] = (
        lambda option: _words(option.text) == words,
        lambda option: _compact(option.text) == compact,
        lambda option: what == "course" and _compact(_code(option.text)) == compact,
        lambda option: what == "course" and _words(_name(option.text)) == words,
        lambda option: words in _words(option.text),
    )
    for test in tests:
        found = [option for option in offered if test(option)]
        if found:
            break
    if len(found) != 1:
        raise _Unmatched(what, query, offered, found, season)
    return found[0]


def _code(text: str) -> str:
    """`FAK-OLD01` of the portal's `FAK-OLD01.Fake History`; empty without a dot."""
    code, dot, _ = text.partition(".")
    return code if dot else ""


def _name(text: str) -> str:
    """`Fake History` of the portal's `FAK-OLD01.Fake History`; empty without a dot."""
    _, dot, name = text.partition(".")
    return name if dot else ""


def _unmatched_error(unmatched: _Unmatched) -> ToolError:
    shown = code(unmatched.query)
    what = unmatched.what
    plural = "seasons" if what == "season" else "courses"
    if unmatched.matches:
        listed = _list(option.text for option in unmatched.matches)
        return tool_error(
            "ambiguous",
            f"{shown} matches {len(unmatched.matches)} {plural}, so none was "
            f"picked. Ask which one is meant, then call again with its name as "
            f"{what}:\n\n{listed}",
        )
    where = (
        "on the student portal's previous-semester grades page"
        if what == "season"
        else f"in {escape_markdown(unmatched.season or 'that season')}"
    )
    if not unmatched.offered:
        return tool_error("not_found", f"The portal lists no {plural} {where}.")
    listed = _list(option.text for option in unmatched.offered)
    return tool_error(
        "not_found",
        f"No {what} {where} matches {shown}. The {plural} offered:\n\n{listed}",
    )


def _list(texts: Iterable[str]) -> Markdown:
    return Markdown("\n".join(f"- {escape_markdown(text)}" for text in texts))


def _words(text: str) -> str:
    """`text` case-folded and NFKC-normalised, as its letters and digits in words."""
    return " ".join(_WORD.findall(unicodedata.normalize("NFKC", text).casefold()))


def _compact(text: str) -> str:
    return _words(text).replace(" ", "")


def _percentage(value: Decimal | None) -> str:
    """`87.5%` for the portal's `87.5000`, as `get_midterm_results` writes it."""
    if value is None:
        return "not published yet"
    rounded = value.quantize(Decimal("0.01")).normalize()
    return f"{rounded:f}%"
