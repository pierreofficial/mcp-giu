"""`get_portal_service_status` (T095) on a dev server backed by `FakePortal`.

Every page here is synthetic. The `fake_portal` fixture checks at teardown that
each request it received passes the portal allow-list.
"""

from datetime import timedelta
from urllib.parse import quote_plus

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page, redirect
from fake_portal import PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH, FakePortal
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.portal_service import UNKNOWN_NOTE
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools.portal_service_status import SERVICES, Service

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

TOOL = "get_portal_service_status"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]
OPEN_HTML = (
    "<html><body><form id='form1'><h1>Fake service page</h1></form></body></html>"
)
ROUND_SELECT = (
    "<select id='ContentPlaceHolder1_ContentPlaceHolder1_DropDownListround'></select>"
)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def server(
    fake_portal: FakePortal,
    *,
    cache: MemoryCache | None = None,
    rate_limiter: RateLimiter | None = None,
    clock: Clock | None = None,
) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
        }
    )

    def cms(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(
            credentials.username, credentials.nt_hash, transport=FakeCms(b"")
        )

    def portal(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=fake_portal,
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    def pool(source: CredentialSource) -> SessionPool:
        return SessionPool(
            source,
            client_factory=cms,
            portal_client_factory=portal,
            rate_limiter=rate_limiter or RateLimiter(clock=clock or Clock()),
            clock=clock or Clock(),
        )

    return create_dev_server(settings, pool_factory=pool, cache=cache)


def closed(reason: str) -> Page:
    return redirect(
        f"/WWW/SystemMessage.aspx?errt=SystemMessage&err={quote_plus(reason)}"
    )


def summer(*labels: str) -> Page:
    spans = "".join(
        f"<span id='ContentPlaceHolder1_ContentPlaceHolder1_Repeater1_"
        f"LabelRoundelagiable_{i}'>{label}</span>"
        for i, label in enumerate(labels)
    )
    return Page(body=f"<html><body>{ROUND_SELECT}{spans}</body></html>")


def remarking(style: str = "display: none;") -> Page:
    return Page(
        body="<html><body><div class='card-body'>"
        f"<div id='divSessionExpired' class='alert alert-danger' style='{style}'>"
        "<strong>Session expired:</strong> Fake banner text.</div>"
        "<form id='form1'></form></div></body></html>"
    )


def exam_excuse(label: str) -> Page:
    return Page(
        body="<html><body><span id='ContentPlaceHolder1_lbl_err_allowed_exams'>"
        f"{label}</span></body></html>"
    )


def by_name(name: str) -> Service:
    return next(s for s in SERVICES if s.name == name)


def serve_all_open(portal: FakePortal) -> None:
    for service in SERVICES:
        portal.pages[service.path] = Page(body=OPEN_HTML)
    portal.pages[by_name("summer-registration").path] = summer("Round 1 is open")
    portal.pages[by_name("remarking").path] = remarking()


def row(body: str, label: str) -> str:
    [line] = [line for line in body.splitlines() if line.startswith(f"| {label} |")]
    return line


def page_paths(portal: FakePortal) -> list[str]:
    return [p for p in portal.paths() if p not in BOOTSTRAP]


@pytest.mark.parametrize("service", SERVICES, ids=lambda s: s.name)
def test_each_service_reports_closed_with_the_portals_reason(
    fake_portal: FakePortal, service: Service
) -> None:
    reason = f"Fake {service.name} is closed until week 3."
    fake_portal.pages[service.path] = closed(reason)

    result = call(server(fake_portal), TOOL, service=service.name)

    body = text(result)
    assert not result.is_error, body
    assert body.startswith("## Student portal service\n")
    assert row(body, service.label) == (
        f"| {service.label} | Closed | The portal says: {reason} | "
        f'`service: "{service.name}"` |'
    )
    assert fake_portal.paths() == [*BOOTSTRAP, service.path]


@pytest.mark.parametrize("service", SERVICES, ids=lambda s: s.name)
def test_each_service_reports_open_when_its_page_loads(
    fake_portal: FakePortal, service: Service
) -> None:
    serve_all_open(fake_portal)

    body = text(call(server(fake_portal), TOOL, service=service.name))

    assert f"| {service.label} | Open |" in row(body, service.label)
    assert page_paths(fake_portal) == [service.path]


def test_a_full_check_lists_every_service_and_sends_only_gets(
    fake_portal: FakePortal,
) -> None:
    serve_all_open(fake_portal)
    fake_portal.pages[by_name("change-group").path] = closed("Fake: closed.")

    body = text(
        call(
            server(fake_portal, rate_limiter=RateLimiter(per_minute=60, burst=60)), TOOL
        )
    )

    assert body.startswith("## Student portal services\n")
    for service in SERVICES:
        assert row(body, service.label)
    assert "| Change group | Closed | The portal says: Fake: closed. |" in body
    assert "Not checked" not in body
    assert {r.method for r in fake_portal.requests} == {"GET"}
    assert page_paths(fake_portal) == [s.path for s in SERVICES]


def test_exam_excuse_names_both_pages(fake_portal: FakePortal) -> None:
    final = by_name("exam-excuse-final")
    midterm = by_name("exam-excuse-midterm")
    fake_portal.pages[final.path] = exam_excuse("No Courses Found")
    fake_portal.pages[midterm.path] = closed("Fake: midterm excuses are closed.")

    body = text(call(server(fake_portal), TOOL, service="Exam excuse"))

    assert row(body, "Final exam excuse").startswith(
        "| Final exam excuse | Open | No Courses Found |"
    )
    assert "| Midterm exam excuse | Closed |" in body
    assert page_paths(fake_portal) == [final.path, midterm.path]


def test_summer_registration_is_closed_when_every_round_is_not_available(
    fake_portal: FakePortal,
) -> None:
    path = by_name("summer-registration").path
    fake_portal.pages[path] = summer(
        "Fake round 2 is not currently available, deadline reached",
        "Fake round 1 is not currently available, deadline reached",
    )

    body = text(call(server(fake_portal), TOOL, service="summer-registration"))

    assert (
        "| Summer courses registration | Closed | The portal says: Fake round 2 is "
        "not currently available, deadline reached Fake round 1 is not currently "
        "available, deadline reached |"
    ) in body


def test_summer_registration_is_open_while_a_round_is(fake_portal: FakePortal) -> None:
    path = by_name("summer-registration").path
    fake_portal.pages[path] = summer(
        "Fake round 2 is open until 1 July",
        "Fake round 1 is not currently available, deadline reached",
    )

    body = text(call(server(fake_portal), TOOL, service="summer-registration"))

    assert (
        "| Summer courses registration | Open | Fake round 2 is open until 1 July; "
        "Fake round 1 is not currently available, deadline reached |"
    ) in body


def test_remarking_with_its_hidden_banner_is_open(fake_portal: FakePortal) -> None:
    fake_portal.pages[by_name("remarking").path] = remarking("display:none")

    body = text(call(server(fake_portal), TOOL, service="remarking"))

    assert "| Exam remarking request | Open |  |" in body
    assert "banner text" not in body


def test_remarking_with_a_visible_banner_is_unknown(fake_portal: FakePortal) -> None:
    fake_portal.pages[by_name("remarking").path] = remarking("color: red")

    body = text(call(server(fake_portal), TOOL, service="remarking"))

    line = row(body, "Exam remarking request")
    assert "| Unknown |" in line
    assert UNKNOWN_NOTE.split(",")[0] in line
    assert "Session expired" not in body
    assert "Fake banner text" not in body


@pytest.mark.parametrize(
    ("service", "page"),
    [
        ("remarking", Page(body=OPEN_HTML)),
        ("summer-registration", Page(body=OPEN_HTML)),
    ],
)
def test_a_page_without_its_landmark_is_layout_changed(
    fake_portal: FakePortal, service: str, page: Page
) -> None:
    fake_portal.pages[by_name(service).path] = page

    result = call(server(fake_portal), TOOL, service=service)

    assert result.is_error
    assert "**Error `layout_changed`:**" in text(result)


def test_an_unknown_service_is_not_found_without_a_request(
    fake_portal: FakePortal,
) -> None:
    result = call(server(fake_portal), TOOL, service="library card")

    body = text(result)
    assert result.is_error
    assert "**Error `not_found`:**" in body
    assert '"change-group"' in body and '"exam-excuse"' in body
    assert "library" not in body
    assert fake_portal.requests == []


def test_the_answer_is_cached_closed_too_until_refresh(fake_portal: FakePortal) -> None:
    service = by_name("change-group")
    fake_portal.pages[service.path] = closed("Fake: closed.")
    cache = MemoryCache()
    tools = server(fake_portal, cache=cache)

    first = text(call(tools, TOOL, service="change-group"))
    fake_portal.pages[service.path] = Page(body=OPEN_HTML)
    cache.advance(timedelta(minutes=5))
    second = text(call(tools, TOOL, service="change-group"))
    cache.advance(timedelta(minutes=11))
    expired = text(call(tools, TOOL, service="change-group"))
    fake_portal.pages[service.path] = closed("Fake: closed again.")
    refreshed = text(call(tools, TOOL, service="change-group", refresh=True))

    assert "| Closed |" in first and "Cached" not in first
    assert "| Closed |" in second
    assert second.endswith("_Cached 5 min ago. Use refresh: true for a fresh copy._")
    assert "| Open |" in expired and "Cached" not in expired
    assert "Fake: closed again." in refreshed and "Cached" not in refreshed
    assert page_paths(fake_portal) == [service.path] * 3


def test_a_full_check_stays_within_the_rate_limit(fake_portal: FakePortal) -> None:
    serve_all_open(fake_portal)
    clock = Clock()
    limiter = RateLimiter(clock=clock)
    cache = MemoryCache()
    tools = server(fake_portal, cache=cache, rate_limiter=limiter, clock=clock)

    # The login takes 3 of the burst of 10, leaving 7 pages.
    first = text(call(tools, TOOL))
    sent = len(fake_portal.paths())
    clock.now += 10
    second = text(call(tools, TOOL))

    assert sent == 10
    assert [row(first, s.label) for s in SERVICES[7:]] == [
        f'| {s.label} | Not checked |  | `service: "{s.name}"` |' for s in SERVICES[7:]
    ]
    assert all("| Open |" in row(first, s.label) for s in SERVICES[:7])
    assert "Ask again in a minute" in first
    assert "Not checked" not in second
    assert "_Cached" in second
    # The second call read only the two services left.
    assert page_paths(fake_portal)[7:] == [s.path for s in SERVICES[7:]]


def test_a_check_the_rate_limit_stops_at_once_is_rate_limited(
    fake_portal: FakePortal,
) -> None:
    serve_all_open(fake_portal)
    clock = Clock()
    limiter = RateLimiter(burst=0, clock=clock)

    result = call(server(fake_portal, rate_limiter=limiter, clock=clock), TOOL)

    assert result.is_error
    assert "**Error `rate_limited`:**" in text(result)
    assert fake_portal.requests == []
