"""Grade tools (T093, P11 R8, R9): `get_midterm_results`, and the grade access
guard every grade tool runs first.

Grade access is the student's choice at sign-in (`store.grade_access`): off
unless the grades box was submitted ticked.
`grade_access_on` runs before anything else in a grade tool: with access off,
the tool returns `GRADE_ACCESS_OFF` as a normal result (not an error) and reads
neither the portal nor the cache (T093 Q3). No tool changes grade access.

`get_midterm_results` GETs `CheckGrade_m.aspx` (no course selected) and lists
each course's midterm percentage. Results are cached per user for 30 minutes
(`GRADES_TTL`) under a `grades:` key, which turning access off deletes; a
cached result says how old it is, and `refresh: true` reads the portal again.
"""

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.midterm_results import (
    MIDTERM_RESULTS_PATH,
    MidtermResult,
    parse_midterm_results,
)
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.grade_access import GRADES_TTL, MIDTERM_RESULTS_KEY
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import (
    code,
    compose,
    escape_markdown,
    heading,
    portal_errors,
)
from giu_cms_mcp.user_context import Cached, UserContext

GRADE_ACCESS_OFF = (
    "Grade access is off. To let your assistant read your grades, reconnect the "
    "connector and tick the grades box."
)
SEE_WEIGHTS = (
    f"To calculate a course's result, get its grade weights first: "
    f"{code('outline(course, task="grades")')}."
)
NO_MIDTERM_RESULTS = "No midterm results are published yet."
GRADE_TOOLS = frozenset(
    {
        "get_course_grades",
        "get_midterm_results",
        "get_previous_semester_grades",
        "get_transcript",
    }
)
"""The tools that call `grade_access_on`: the website's tools reference marks
them "needs grade access" (T105). `tests/unit/test_grade_tools.py` keeps this
list equal to the tools whose module calls `grade_access_on`."""
_RESULTS = TypeAdapter(list[MidtermResult])


def register(server: GiuServer) -> None:
    """Add the grade tools to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_midterm_results(
        ctx: Context[ServerState, Any], refresh: bool = False
    ) -> str:
        """List the student's midterm results: each course with its midterm
        percentage, from the GIU student portal.

        Grades are only read if the student turned grade access on when they
        connected; otherwise the reply says how to turn it on, and nothing is
        read. Results are cached for 30 minutes; a cached result says how old
        it is, and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        if not await grade_access_on(ctx, user):
            return GRADE_ACCESS_OFF
        with portal_errors():
            results = await read_midterm_results(user)
        return format_midterm_results(results.value, cached_age=results.age)


async def grade_access_on(ctx: Context[ServerState, Any], user: UserContext) -> bool:
    """Whether the caller turned grade access on. Every grade tool checks this
    before any portal request or cached read (T093). False on a server without
    a grade access store."""
    store = ctx.request_context.lifespan_context.grade_access
    if store is None:
        return False
    return await asyncio.to_thread(store.has_grade_access, user.user_id)


async def read_midterm_results(user: UserContext) -> Cached[list[MidtermResult]]:
    """The midterm results page, parsed, cached per user for `GRADES_TTL`.

    Call only with grade access on. Raises the portal's errors as they are, for
    `portal_errors`; errors are not cached.
    """

    async def read() -> list[MidtermResult]:
        response = await user.portal_get(MIDTERM_RESULTS_PATH)
        try:
            html = response.text
        finally:
            response.close()
        return parse_midterm_results(html)

    return await user.cached(MIDTERM_RESULTS_KEY, GRADES_TTL, _RESULTS, read)


def format_midterm_results(
    results: Sequence[MidtermResult], *, cached_age: timedelta | None = None
) -> str:
    """One line per course with its percentage; see `get_midterm_results`."""
    title = heading("Midterm results")
    if not results:
        return compose(title, NO_MIDTERM_RESULTS, cached_age=cached_age)
    lines = [
        f"- {escape_markdown(result.course)}: {_percentage(result.percentage)}"
        for result in results
    ]
    return compose(title, "\n".join(lines), SEE_WEIGHTS, cached_age=cached_age)


def _percentage(value: Decimal | None) -> str:
    """`87.5%` for the portal's `87.5000`: rounded to two decimals, no trailing zeros."""
    if value is None:
        return "not published yet"
    rounded = value.quantize(Decimal("0.01")).normalize()
    return f"{rounded:f}%"
