"""`get_course_grades` (T097, P11 R9, R14, user story 7): one course's quiz and
assignment grades from the student portal.

Grade access is checked first (`grade_access_on`, T093): with it off the tool
returns `GRADE_ACCESS_OFF` and reads neither the portal nor the cache.

Otherwise the tool GETs `CheckGrade_m.aspx`, matches `course` to one option of
the page's course list and posts back that one choice (`portal_select`, T096):
two requests. The match runs on the page just read, before anything is posted,
so an unknown or ambiguous course costs only the GET. Matching, against the
option labels (shaped like `CODE-NUMBER.Course Name`), with the normalisation of
CMS course arguments (case-insensitive, NFKC, punctuation as spaces); the first
step that finds anything decides:

1. the whole label;
2. the code (the label up to its first `.`), letters and digits only;
3. the name (after the first `.`);
4. part of the label, as words (`fake studies`);
5. part of the label, letters and digits only (`csen401` in `CSEN 401`).

No match is `not_found` listing the courses offered; several are `ambiguous`
listing them, and none is picked (T097 Q2: `course` is required; the midterm
overview of every course is `get_midterm_results`).

Results are cached per user and course argument for 30 minutes (`GRADES_TTL`)
under a `grades:` key, so turning access off deletes them; `refresh: true`
reads the portal again. Errors are not cached.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.course_grades import (
    COLUMNS,
    COURSE_GRADES_PATH,
    COURSE_LIST_TARGET,
    GradeItem,
    parse_course_grades,
)
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.grade_access import GRADES_KEY_PREFIX, GRADES_TTL
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import _compact, _words
from giu_cms_mcp.tools.grades import GRADE_ACCESS_OFF, grade_access_on
from giu_cms_mcp.tools.output import (
    Markdown,
    code,
    compose,
    heading,
    portal_errors,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

NO_COURSE_GRADES = "No quiz or assignment grades are published for this course yet."
MAX_COURSE_LENGTH = 100
COURSE_GRADES_KEY_PREFIX = f"{GRADES_KEY_PREFIX}course:"
SEE_MIDTERMS = Markdown(
    f"For every course's midterm percentage, call {code(tool_call('get_midterm_results'))}."
)


@dataclass(frozen=True)
class CourseGrades:
    """One course's grades: its label on the portal and its graded items."""

    course: str
    items: list[GradeItem] = field(default_factory=list)


_GRADES = TypeAdapter(CourseGrades)


def register(server: GiuServer) -> None:
    """Add `get_course_grades` to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_course_grades(
        ctx: Context[ServerState, Any], course: str, refresh: bool = False
    ) -> str:
        """Get the student's quiz and assignment grades for one course, from
        the GIU student portal: each item with its type, name, grade and who
        graded it.

        course is a course code (such as CSEN 401) or part of the course name,
        as listed on the portal's grades page; several matching courses return
        the candidates. For the midterm percentage of every course at once, use
        get_midterm_results instead.

        Grades are only read if the student turned grade access on when they
        connected; otherwise the reply says how to turn it on, and nothing is
        read. Results are cached for 30 minutes; a cached result says how old
        it is, and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        if not await grade_access_on(ctx, user):
            return GRADE_ACCESS_OFF
        query = _query(course)
        with portal_errors():
            grades = await read_course_grades(user, query)
        return format_course_grades(grades.value, cached_age=grades.age)


def course_grades_key(query: str) -> str:
    """The cache key of a course argument: its words, so `CSEN 401` and `csen-401` share one."""
    return COURSE_GRADES_KEY_PREFIX + _words(query)


async def read_course_grades(user: UserContext, query: str) -> Cached[CourseGrades]:
    """The grades of the course `query` names, cached per user and argument.

    Call only with grade access on. Raises `ToolError` (`not_found`,
    `ambiguous`) before anything is posted, and the portal's errors as they
    are, for `portal_errors`; errors are not cached.
    """

    async def read() -> CourseGrades:
        chosen: list[Option] = []

        def choose(options: Sequence[Option]) -> str:
            option = match_course_option(options, query)
            chosen.append(option)
            return option.value

        response = await user.portal_select(
            COURSE_GRADES_PATH, (COURSE_LIST_TARGET, choose)
        )
        try:
            html = response.text
        finally:
            response.close()
        # The page is read again if the student signs in again meanwhile (T143): the
        # last choice is the one this answer is for.
        option = chosen[-1]
        return CourseGrades(option.text, parse_course_grades(html, option.value))

    return await user.cached(course_grades_key(query), GRADES_TTL, _GRADES, read)


def match_course_option(options: Sequence[Option], query: str) -> Option:
    """The one course option `query` names (see the module docstring).

    Raises `ToolError`: `not_found` when the list has no course or none
    matches, `ambiguous` when several do.
    """
    courses = [o for o in options if o.value.strip() and o.text]
    if not courses:
        raise tool_error(
            "not_found",
            "The portal's grades page lists no courses for you right now. "
            + SEE_MIDTERMS,
        )
    matched = _match(courses, query)
    if len(matched) == 1:
        return matched[0]
    shown = code(query)
    if not matched:
        raise tool_error(
            "not_found",
            f"No course on the portal's grades page matches {shown}. "
            "Call again with one of these as course:\n\n" + _labels(courses),
        )
    raise tool_error(
        "ambiguous",
        f"{shown} matches {len(matched)} courses on the portal's grades page, so "
        "none was picked. Ask which one is meant, then call again with its "
        "label as course:\n\n" + _labels(matched),
    )


def format_course_grades(
    grades: CourseGrades, *, cached_age: timedelta | None = None
) -> str:
    """A table with one row per graded item; see `get_course_grades`."""
    title = heading(f"Grades: {grades.course}")
    course = _code(grades.course) or grades.course
    weights = (
        "To calculate a result in this course, get its grade weights first: "
        f"{code(tool_call('outline', course=course, task='grades'))}."
    )
    if not grades.items:
        return compose(title, NO_COURSE_GRADES, weights, cached_age=cached_age)
    rows = [(i.kind, i.element, i.grade, i.staff) for i in grades.items]
    return compose(title, table(COLUMNS, rows), weights, cached_age=cached_age)


def _query(course: str) -> str:
    query = " ".join(course.split()) if isinstance(course, str) else ""
    if not _words(query) or len(query) > MAX_COURSE_LENGTH:
        raise tool_error(
            "not_found",
            "course must be a course code (such as CSEN 401) or part of a course "
            "name, as listed on the portal's grades page.",
        )
    return query


def _match(courses: list[Option], query: str) -> list[Option]:
    """The options the first matching step finds."""
    words = _words(query)
    compact = _compact(query)
    steps: tuple[Callable[[Option], bool], ...] = (
        lambda o: _words(o.text) == words,
        lambda o: _compact(_code(o.text)) == compact,
        lambda o: _words(_name(o.text)) == words,
        lambda o: words in _words(o.text),
        lambda o: compact in _compact(o.text),
    )
    for step in steps:
        found = [o for o in courses if step(o)]
        if found:
            return found
    return []


def _code(label: str) -> str:
    """`CSEN-401` of `CSEN-401.Course Name`; empty without a `.`."""
    code_part, dot, _ = label.partition(".")
    return code_part if dot else ""


def _name(label: str) -> str:
    """`Course Name` of `CSEN-401.Course Name`; the whole label without a `.`."""
    _, dot, name = label.partition(".")
    return name if dot else label


def _labels(options: Sequence[Option]) -> Markdown:
    return Markdown("\n".join(f"- {code(o.text)}" for o in options))
