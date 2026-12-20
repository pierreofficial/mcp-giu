"""Resolve a tool's `course` argument to one course in one season (P02 R5, R11).

Tools that take `course` (and an optional `season`) call `resolve_course`. It
reads the all-courses page once, through the per-user cache (`read_all_courses`,
T041), and returns a `ResolvedCourse`, or raises a `ToolError` (`not_found` or
`ambiguous`, plus the CMS errors of `cms_errors`). When the cached course list
doesn't resolve the argument, the page is read fresh once and matched again, so a
course added since it was cached is still found. `match_course` does the same on
seasons that are already parsed.

Matching, against the student's courses in the given season, or in every
season when none is given (docs/engineering/design-system.md#course-arguments):

1. **ID.** An int, or a string of ASCII digits, matches the course with that
   courseId. If no course has that ID, the digits are matched as text below.
2. **Exact code.** Letters and digits only, case-insensitive: `CSEN401`,
   `csen 401` and `CSEN-401` all match `CSEN 401`.
3. **Exact name.** The whole name, normalised as below: `example programming
   lab` matches it, and `Mathematics I` matches `Mathematics I` alone rather
   than also `Mathematics II`.
4. **Partial name.** Case-insensitive and Unicode-normalised (NFKC), with
   punctuation and spacing reduced to single spaces, the text must appear in
   `{code} {name}`: `programming`, `Programming Lab`, `401` and
   `CSEN 401 – Example Programming Lab` all match `CSEN 401` Example
   Programming Lab.

The first step that matches anything decides; later steps aren't tried.
Dropped courses (`Canceled`) are left out, since the CMS doesn't open their
pages. Matches with the same code are one course taken in several seasons.
Several courses are `ambiguous`, listing every match with its courseId and
seasonId; none is picked (T019 Q1). One course in several seasons resolves to
the latest (highest seasonId); when no season was given, `note` says which
season was chosen (T019 Q2).
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH, Season, parse_all_courses
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.store.cache import COURSE_LIST_TTL, COURSES_ALL_KEY
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    code,
    escape_markdown,
    inline_id,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

ALL_COURSES_NOT_FOUND = "The CMS page with all your courses was not found."
SEE_COURSES = Markdown(
    f"Call {code(tool_call('list_courses', season='all'))} to see your courses "
    "in every season with their courseId and seasonId."
)
_SHOWN_LENGTH = 60
_WORD = re.compile(r"[^\W_]+")

type SeasonArgument = int | str | None
_SEASONS = TypeAdapter(list[Season])
type _Entry = tuple[Season, Course]


@dataclass(frozen=True)
class ResolvedCourse:
    """The one course a `course` argument names, and the season it was taken in."""

    course: Course
    season: Season
    note: Markdown | None
    """Which season was chosen, when no season was given and the course is in
    several seasons or not in the current one; else None. Tools put it in their
    output, just after the heading."""


def season_title(season: Season) -> Markdown:
    """`Winter 2026 (`seasonId: 70`, current)`, escaped."""
    details = inline_id("seasonId", season.season_id)
    if season.current:
        details = Markdown(f"{details}, current")
    if not season.title:
        return Markdown(f"season ({details})")
    return Markdown(f"{escape_markdown(season.title)} ({details})")


async def resolve_course(
    user: UserContext, course: str | int, season: SeasonArgument = None
) -> ResolvedCourse:
    """Resolve `course` within `season` (a seasonId, "current", or None for any).

    Checks both arguments before any CMS request, then reads the all-courses
    page (from the cache when it can: a miss on cached data is matched once more on
    a fresh read). Raises `ToolError`: see `match_course` and `cms_errors`.
    """
    _course_query(course)
    _season_argument(season)
    seasons = await read_all_courses(user)
    if seasons.age is None:
        return match_course(seasons.value, course, season)
    try:
        return match_course(seasons.value, course, season)
    except ToolError:
        pass
    fresh = await read_all_courses(user.refreshing())
    return match_course(fresh.value, course, season)


async def read_all_courses(user: UserContext) -> Cached[list[Season]]:
    """The all-courses page's seasons, cached per user for `COURSE_LIST_TTL`.

    Raises `ToolError` for CMS errors (`cms_errors`).
    """

    async def read() -> list[Season]:
        with cms_errors(ALL_COURSES_NOT_FOUND):
            response = await user.cms_get(ALL_COURSES_PATH)
            response.raise_for_status()
            return parse_all_courses(response.text)

    return await user.cached(COURSES_ALL_KEY, COURSE_LIST_TTL, _SEASONS, read)


def match_course(
    seasons: Sequence[Season], course: str | int, season: SeasonArgument = None
) -> ResolvedCourse:
    """Resolve `course` against `seasons` (from `parse_all_courses`).

    Raises `ToolError`: `not_found` for an invalid argument, an unknown season,
    no match or only dropped matches; `ambiguous` with every match when they
    are several courses, or one code with several courseIds in one season.
    """
    course_id, query = _course_query(course)
    wanted = _season_argument(season)
    scope = _scope(seasons, wanted)
    shown = _shown(query)
    where = "" if wanted is None else f" in season {scope[0].season_id}"

    matched = _match(course_id, query, [(s, c) for s in scope for c in s.courses])
    if not matched:
        raise tool_error(
            "not_found", f"No course matches {shown}{where}. {SEE_COURSES}"
        )
    active = [entry for entry in matched if entry[1].active]
    if not active:
        raise tool_error(
            "not_found",
            f"{shown} matches only courses you dropped{where}, and the CMS doesn't "
            f"open a dropped course. {SEE_COURSES}",
        )

    by_code: dict[str, list[_Entry]] = {}
    for entry in active:
        by_code.setdefault(_compact(entry[1].code), []).append(entry)
    if len(by_code) > 1:
        raise _ambiguous(shown, active)
    (taken,) = by_code.values()
    latest = max(s.season_id for s, _ in taken)
    chosen = [entry for entry in taken if entry[0].season_id == latest]
    if len(chosen) > 1:
        raise _ambiguous(shown, chosen)

    found_season, found = chosen[0]
    note = None
    others = sorted({s.season_id for s, _ in taken} - {latest}, reverse=True)
    if wanted is None and (others or not found_season.current):
        note = _note(found_season, others)
    return ResolvedCourse(found, found_season, note)


def _course_query(course: str | int) -> tuple[int | None, str]:
    """The courseId the argument could be (or None), and its text, whitespace collapsed."""
    if isinstance(course, bool) or not isinstance(course, int | str):
        raise _invalid_course()
    if isinstance(course, int):
        if course <= 0:
            raise _invalid_course()
        return course, str(course)
    query = " ".join(course.split())
    if not query:
        raise _invalid_course()
    if query.isascii() and query.isdigit():
        return int(query), query
    return None, query


def _invalid_course() -> ToolError:
    return tool_error(
        "not_found",
        "course must be a course code (such as CSEN 401), part of a course name, "
        f"or a courseId. {SEE_COURSES}",
    )


def _season_argument(season: SeasonArgument) -> int | Literal["current"] | None:
    if season is None:
        return None
    if isinstance(season, str):
        word = season.strip().casefold()
        if word == "current":
            return "current"
        if word.isascii() and word.isdigit():
            season = int(word)
    if isinstance(season, int) and not isinstance(season, bool) and season > 0:
        return season
    raise tool_error(
        "not_found",
        'season must be "current" or a seasonId (a number such as 70), or left '
        f"out to use the latest season that has the course. {SEE_COURSES}",
    )


def _scope(
    seasons: Sequence[Season], wanted: int | Literal["current"] | None
) -> list[Season]:
    if wanted is None:
        return list(seasons)
    if wanted == "current":
        found = [s for s in seasons if s.current]
        if not found:
            raise tool_error(
                "not_found",
                "The CMS doesn't mark any of your seasons as current. Leave season "
                f"out, or give a seasonId. {SEE_COURSES}",
            )
        return found
    found = [s for s in seasons if s.season_id == wanted]
    if not found:
        raise tool_error(
            "not_found", f"You have no courses in season {wanted}. {SEE_COURSES}"
        )
    return found


def _match(course_id: int | None, query: str, entries: list[_Entry]) -> list[_Entry]:
    """The entries the first matching step finds: ID, exact code, exact name, then partial name."""
    if course_id is not None:
        by_id = [e for e in entries if e[1].course_id == course_id]
        if by_id:
            return by_id
    compact = _compact(query)
    by_code = [e for e in entries if compact and _compact(e[1].code) == compact]
    if by_code:
        return by_code
    words = _words(query)
    if not words:
        return []
    by_name = [e for e in entries if _words(e[1].name) == words]
    if by_name:
        return by_name
    return [e for e in entries if words in _words(f"{e[1].code} {e[1].name}")]


def _words(text: str) -> str:
    """`text` case-folded and NFKC-normalised, as its letters and digits in words."""
    return " ".join(_WORD.findall(unicodedata.normalize("NFKC", text).casefold()))


def _compact(text: str) -> str:
    """`text`'s letters and digits only, case-folded: `CSEN 401` is `csen401`."""
    return _words(text).replace(" ", "")


def _shown(query: str) -> Markdown:
    """The student's argument in a code span, cut to a readable length."""
    if len(query) > _SHOWN_LENGTH:
        query = query[: _SHOWN_LENGTH - 1].rstrip() + "\N{HORIZONTAL ELLIPSIS}"
    return code(query)


def _ambiguous(shown: Markdown, entries: list[_Entry]) -> ToolError:
    ordered = sorted(
        entries, key=lambda e: (-e[0].season_id, e[1].code, e[1].course_id)
    )
    rows = [(c.code, c.name, c.course_id, s.season_id) for s, c in ordered]
    return tool_error(
        "ambiguous",
        f"{shown} matches {len(entries)} courses, so none was picked. Ask which one "
        "is meant, then call again with its courseId as course and its seasonId "
        "as season:\n\n" + table(["Code", "Name", "courseId", "seasonId"], rows),
    )


def _note(season: Season, others: list[int]) -> Markdown:
    note = f"_No season given: showing {season_title(season)}, the latest season with this course."
    if others:
        listed = ", ".join(inline_id("seasonId", other) for other in others)
        note += f" Also in: {listed}."
    return Markdown(note + "_")
