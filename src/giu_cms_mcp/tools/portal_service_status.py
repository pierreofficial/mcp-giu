"""`get_portal_service_status` (P11 R11, T095).

Says whether each seasonal student-portal service is open. Each service page is
read with one GET (`UserContext.portal_get`): a redirect to the portal's
`SystemMessage.aspx` means closed, with the portal's reason
(`PortalServiceClosed`); a page that loads is read by
`parsers.portal_service` (open, or for two services what the page says). A
closed service is a normal answer here, not an error (T095 Q4).

Each service's answer is cached per user for 15 minutes, closed ones too
(T095 Q3); `refresh: true` reads the portal again. With `service`, one page
(two for exam excuse) is read. Without it every service is, in order. A cold
check costs the 3-hop portal login plus 9 pages, more than the burst of 10
requests the CMS and portal share (T095 Q1): when the rate limit stops the
check part way, the services read so far are shown and the rest are marked not
checked. They are cached, so asking again shortly reads only the rest.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.parsers.portal_service import PageState, open_page_state
from giu_cms_mcp.portal.client import PortalServiceClosed
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.output import (
    Markdown,
    compose,
    escape_markdown,
    heading,
    inline_id,
    oldest,
    portal_errors,
    table,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

SERVICE_STATUS_TTL = timedelta(minutes=15)
_EXT = "/GIUb/EXTStudent/"
_STATE = TypeAdapter(PageState)
_HEADERS = ["Service", "State", "Details", "service"]


@dataclass(frozen=True)
class Service:
    """One seasonal portal service page."""

    name: str
    """The `service` argument that selects it."""
    label: str
    path: str
    kind: str = "plain"
    """How `parsers.portal_service.open_page_state` reads it when it loads."""


SERVICES: tuple[Service, ...] = (
    Service("change-group", "Change group", _EXT + "ChangeGroupRequest_m.aspx"),
    Service(
        "summer-language-courses",
        "Summer language courses",
        _EXT + "SummerLanguageCoursesRegistration_m.aspx",
    ),
    Service(
        "electives",
        "Electives selection",
        _EXT + "Electives/StudentElevtivesSelection.aspx",
    ),
    Service("major-declaration", "Major declaration", _EXT + "MajorDeclarationV2.aspx"),
    Service(
        "thesis-topic-upload",
        "Thesis topic upload",
        _EXT + "UploadThesisTopicFile_m.aspx",
    ),
    Service(
        "summer-registration",
        "Summer courses registration",
        _EXT + "Summer/Registration_m.aspx",
        "summer_registration",
    ),
    Service(
        "exam-excuse-final",
        "Final exam excuse",
        _EXT + "ExamExcuseFinal.aspx",
        "exam_excuse",
    ),
    Service(
        "exam-excuse-midterm",
        "Midterm exam excuse",
        _EXT + "ExamExcuse_m.aspx",
        "exam_excuse",
    ),
    Service(
        "remarking",
        "Exam remarking request",
        _EXT + "StudentRemarkingRequest.aspx",
        "remarking",
    ),
)
GROUPS: dict[str, tuple[str, ...]] = {
    "exam-excuse": ("exam-excuse-final", "exam-excuse-midterm"),
}


@dataclass(frozen=True)
class ServiceStatus:
    """A service's answer, or `None` for one the rate limit left unchecked."""

    service: Service
    page: PageState | None
    age: timedelta | None = None


def register(server: GiuServer) -> None:
    """Add the portal service status tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_portal_service_status(
        ctx: Context[ServerState, Any],
        service: str | None = None,
        refresh: bool = False,
    ) -> str:
        """Say whether seasonal student-portal services are open, as a table.

        Services (`service` names): "change-group", "summer-language-courses",
        "electives", "major-declaration", "thesis-topic-upload",
        "summer-registration", "exam-excuse" (both "exam-excuse-final" and
        "exam-excuse-midterm") and "remarking". When the student asks about one
        service, pass its name: that reads one page. Leaving `service` out
        checks all of them, which can take two calls when other requests were
        just made; services not checked yet say so.

        Each row is Open, Closed (with the portal's own reason, such as a date
        it closed or a message that it isn't available), Unknown (the page
        loaded but its state can't be read) or Not checked. Open means the
        portal shows the service's page; the student may still not be eligible
        (Details gives what the page says, such as "No Courses Found"). This
        only reads the pages: nothing is submitted.

        Each answer is cached for 15 minutes; a cached result says how old it
        is, and refresh: true reads the portal again.
        """
        selected = _select(service)
        user = user_context(ctx, refresh=refresh)
        with portal_errors():
            statuses = await check_services(user, selected)
        return format_statuses(statuses, all_services=service is None)


def _normal(name: str) -> str:
    return "-".join(name.casefold().replace("_", " ").split())


def _select(name: str | None) -> tuple[Service, ...]:
    if name is None:
        return SERVICES
    wanted = _normal(name)
    names = GROUPS.get(wanted, (wanted,))
    found = tuple(s for s in SERVICES if s.name in names or _normal(s.label) == wanted)
    if found:
        return found
    valid = ", ".join(f'"{n}"' for n in (*(s.name for s in SERVICES), *GROUPS))
    raise tool_error(
        "not_found",
        f"That isn't a portal service. service must be one of {valid}, or left "
        "out to check them all.",
    )


async def check_services(
    user: UserContext, services: Sequence[Service]
) -> list[ServiceStatus]:
    """Each service's state, in order, each through the per-user cache.

    If the rate limit stops the check after at least one service was read, the
    rest are returned unchecked; if it stops the first, `RateLimitedError` is
    raised. Other portal errors are raised as they are.
    """
    statuses: list[ServiceStatus] = []
    for index, service in enumerate(services):
        try:
            found = await read_service(user, service)
        except RateLimitedError:
            if not statuses:
                raise
            statuses.extend(ServiceStatus(s, None) for s in services[index:])
            break
        statuses.append(ServiceStatus(service, found.value, found.age))
    return statuses


async def read_service(user: UserContext, service: Service) -> Cached[PageState]:
    """One service's state, cached per user for `SERVICE_STATUS_TTL`."""

    async def read() -> PageState:
        try:
            response = await user.portal_get(service.path)
        except PortalServiceClosed as closed:
            return PageState("closed", reason=closed.reason)
        try:
            return open_page_state(service.kind, response.text)
        finally:
            response.close()

    key = f"portal_service:{service.name}"
    return await user.cached(key, SERVICE_STATUS_TTL, _STATE, read)


def format_statuses(statuses: Sequence[ServiceStatus], *, all_services: bool) -> str:
    """The statuses as a table; see `get_portal_service_status`."""
    title = "Student portal services" if all_services else "Student portal service"
    rows = [_row(s) for s in statuses]
    unchecked = [s for s in statuses if s.page is None]
    note = ""
    if unchecked:
        note = (
            "Some services weren't checked: GIU MCP's own short limit on CMS and "
            "portal requests for one student is used up. Ask again in a minute; the "
            "services already checked are cached, so only the rest are read."
        )
    return compose(
        heading(title),
        table(_HEADERS, rows),
        note,
        cached_age=oldest(s.age for s in statuses),
    )


def _row(status: ServiceStatus) -> list[str | int]:
    page = status.page
    name = inline_id("service", status.service.name)
    if page is None:
        return [status.service.label, "Not checked", "", name]
    if page.state == "closed":
        details = (
            Markdown(f"The portal says: {escape_markdown(page.reason)}")
            if page.reason
            else "The portal gave no reason."
        )
    else:
        details = Markdown("; ".join(escape_markdown(n) for n in page.notes))
    return [status.service.label, page.state.capitalize(), details, name]
