"""`get_pending_evaluations` (P11 R10, D16): the evaluations the student still has to do.

Reads the portal's staff and course evaluation pages with one GET each (T094)
and lists the staff members and courses in their dropdowns. It never opens or
submits an evaluation: choosing an entry is a postback, which the portal gate
blocks (T089). The portal keeps the transcript locked until every staff
evaluation is done, so the result says so while staff evaluations are pending.

A page the portal reports closed (its `SystemMessage.aspx` redirect) is a
result, not an error: "not open now", with the portal's reason. The result is
cached per user for 15 minutes, but not when a page was closed (D16 decision
6); `refresh: true` reads the portal again.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.portal_evaluations import (
    COURSE_PATH,
    STAFF_PATH,
    parse_pending_courses,
    parse_pending_staff,
)
from giu_cms_mcp.portal.client import PortalServiceClosed
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import (
    Markdown,
    compose,
    escape_markdown,
    heading,
    portal_errors,
    table,
)
from giu_cms_mcp.user_context import Cached, UserContext

PENDING_EVALUATIONS_TTL = timedelta(minutes=15)
PENDING_EVALUATIONS_KEY = "portal:evaluations"


@dataclass(frozen=True)
class EvaluationList:
    """One evaluation page: what is pending, or that the page is closed."""

    open: bool
    pending: tuple[str, ...] = ()
    """Staff names or course names, as the portal shows them, in its order."""
    reason: str = ""
    """The portal's reason when closed ("" if it gave none)."""


@dataclass(frozen=True)
class PendingEvaluations:
    """The staff and course evaluations the student still has to do."""

    staff: EvaluationList
    courses: EvaluationList


_PENDING = TypeAdapter(PendingEvaluations)


class _NotCached(Exception):
    """Carries a result with a closed page out of `UserContext.cached`, so it isn't stored."""

    def __init__(self, result: PendingEvaluations) -> None:
        super().__init__()
        self.result = result


def register(server: GiuServer) -> None:
    """Add `get_pending_evaluations` to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_pending_evaluations(
        ctx: Context[ServerState, Any], refresh: bool = False
    ) -> str:
        """List the staff and course evaluations the student still has to do.

        Reads the student portal's evaluation pages and returns the names of
        the staff members and courses still to evaluate. The portal keeps the
        transcript locked until every staff evaluation is done, so call this
        when the student asks why they can't see their transcript or what they
        still have to evaluate. Outside the evaluation period the reply says
        evaluations are not open now, with the portal's reason. This tool only
        reads: the student does the evaluations themselves on the portal. The
        result is cached for 15 minutes; a cached result says how old it is,
        and refresh: true reads the portal again.
        """
        user = user_context(ctx, refresh=refresh)
        result = await read_pending_evaluations(user)
        return format_pending_evaluations(result.value, cached_age=result.age)


async def read_pending_evaluations(user: UserContext) -> Cached[PendingEvaluations]:
    """Both evaluation pages, cached per user for `PENDING_EVALUATIONS_TTL`.

    A result with a closed page is returned but not cached. Raises `ToolError`
    for portal errors (`portal_errors`), which are never cached either.
    """

    async def read() -> PendingEvaluations:
        result = PendingEvaluations(
            staff=await _read_page(user, STAFF_PATH, parse_pending_staff),
            courses=await _read_page(user, COURSE_PATH, parse_pending_courses),
        )
        if not (result.staff.open and result.courses.open):
            raise _NotCached(result)
        return result

    with portal_errors():
        try:
            return await user.cached(
                PENDING_EVALUATIONS_KEY, PENDING_EVALUATIONS_TTL, _PENDING, read
            )
        except _NotCached as not_cached:
            return Cached(not_cached.result, None)


async def _read_page(
    user: UserContext, path: str, parse: Callable[[str], tuple[str, ...]]
) -> EvaluationList:
    try:
        response = await user.portal_get(path)
    except PortalServiceClosed as closed:
        return EvaluationList(open=False, reason=closed.reason)
    try:
        return EvaluationList(open=True, pending=parse(response.text))
    finally:
        response.close()


_TRANSCRIPT_LOCKED = (
    "The portal keeps the transcript locked until every staff evaluation is done."
)
_ON_THE_PORTAL = (
    "Evaluations are done on the student portal; this server only reads them."
)


def format_pending_evaluations(
    evaluations: PendingEvaluations, *, cached_age: timedelta | None = None
) -> str:
    """The pending evaluations as Markdown: a heading, then staff and courses."""
    staff, courses = evaluations.staff, evaluations.courses
    title = heading("Pending evaluations")
    if not staff.open and not courses.open:
        return compose(
            title,
            "Evaluations are not open now, so there is nothing to evaluate.",
            *_reasons(staff, courses),
            cached_age=cached_age,
        )
    if staff.open and courses.open and not staff.pending and not courses.pending:
        return compose(
            title,
            "Nothing pending: every staff and course evaluation is done.",
            cached_age=cached_age,
        )
    blocks: list[str] = [
        title,
        *_section("Staff evaluations", "Staff member", "staff", staff),
        *_section("Course evaluations", "Course", "course", courses),
    ]
    if staff.pending or courses.pending:
        blocks.append(_ON_THE_PORTAL)
    return compose(*blocks, cached_age=cached_age)


def _section(
    title: str, column: str, kind: str, evaluations: EvaluationList
) -> list[str]:
    count = len(evaluations.pending)
    if not evaluations.open:
        return [
            heading(title, level=3),
            f"{kind.capitalize()} evaluations are not open now."
            + _said(evaluations.reason),
        ]
    if not count:
        return [heading(title, level=3), f"No {kind} evaluations pending."]
    blocks: list[str] = [
        heading(f"{title} ({count} pending)", level=3),
        table([column], [(name,) for name in evaluations.pending]),
    ]
    if kind == "staff":
        blocks.append(_TRANSCRIPT_LOCKED)
    return blocks


def _reasons(*pages: EvaluationList) -> list[str]:
    reasons = dict.fromkeys(page.reason for page in pages if page.reason)
    return [Markdown(f"The portal says: {escape_markdown(r)}") for r in reasons]


def _said(reason: str) -> str:
    return f" The portal says: {escape_markdown(reason)}" if reason else ""
