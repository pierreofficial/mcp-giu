"""`get_exam_seats` (T092) on a dev server whose portal session goes to `FakePortal`."""

from datetime import timedelta
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page, redirect
from fake_portal import FakePortal
from tool_harness import HTML, MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.exam_seats import EXAM_SEATS_PATH
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools.exam_seats import EXAM_SEATS_TTL, NO_SEATS

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "portal" / "exam_seats"
CLOSED = "/WWW/SystemMessage.aspx?err=Exam+seats+are+not+available+yet."


@pytest.fixture
def app(fake_cms: FakeCms, fake_portal: FakePortal) -> GiuServer:
    return server(fake_cms, fake_portal)


def server(
    fake_cms: FakeCms, fake_portal: FakePortal, cache: MemoryCache | None = None
) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
        }
    )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def cms(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        def portal(credentials: CmsCredentials) -> PortalClient:
            return PortalClient(
                credentials.username,
                credentials.nt_hash,
                transport=fake_portal,
                kill_switch=KillSwitch(),
                portal_kill_switch=PortalKillSwitch(),
            )

        return SessionPool(source, client_factory=cms, portal_client_factory=portal)

    return create_dev_server(settings, pool_factory=pool_factory, cache=cache)


def serve(fake_portal: FakePortal, name: str) -> None:
    body = (FIXTURES / f"{name}.html").read_text(encoding="utf-8")
    fake_portal.pages[EXAM_SEATS_PATH] = Page(body=body, headers=HTML)


def seat_requests(fake_portal: FakePortal) -> int:
    return fake_portal.paths().count(EXAM_SEATS_PATH)


def test_several_exams_are_one_sorted_table_with_every_column(
    app: GiuServer, fake_portal: FakePortal
) -> None:
    serve(fake_portal, "several")

    result = call(app, "get_exam_seats")

    assert not result.is_error
    assert text(result) == (
        "## Exam seats\n"
        "\n"
        "| Date | Day | Start | End | Course - Season | Hall | Seat | Type |\n"
        "|---|---|---|---|---|---|---|---|\n"
        "| 21/12/2026 (2026-12-21) | Monday | 9:00 AM | 11:00 AM | "
        "Example Mathematics - Winter 2026 | Exam Hall 1 | 108 | Final |\n"
        "| 21/12/2026 (2026-12-21) | Monday | 3:00 PM | 5:00 PM | "
        "Example Programming - Winter 2026 | Exam Hall 3 | 42 | Midterm |\n"
        "| 23/12/2026 (2026-12-23) | Wednesday | 12:30 PM | 2:30 PM | "
        "Example Networks - Winter 2026 | Hall B1 | 17 | Final |\n"
        "| 05/01/2027 (2027-01-05) | Tuesday | 11:15 AM | 12:45 PM | "
        "Example German & Writing - Winter 2026 | Lab C7.02 | 5 | Makeup |"
    )
    assert seat_requests(fake_portal) == 1


def test_no_published_seats_says_so_and_points_to_the_cms(
    app: GiuServer, fake_portal: FakePortal
) -> None:
    serve(fake_portal, "empty")

    result = call(app, "get_exam_seats")

    assert not result.is_error
    assert text(result) == f"## Exam seats\n\n{NO_SEATS}"
    assert "full exam timetable is announced on the CMS" in NO_SEATS


def test_a_changed_page_is_layout_changed(
    app: GiuServer, fake_portal: FakePortal
) -> None:
    serve(fake_portal, "layout_changed")

    result = call(app, "get_exam_seats")

    assert result.is_error
    assert "**Error `layout_changed`:**" in text(result)
    assert "Example" not in text(result)


def test_a_closed_service_is_service_closed_with_the_reason(
    app: GiuServer, fake_portal: FakePortal
) -> None:
    fake_portal.pages[EXAM_SEATS_PATH] = redirect(CLOSED)

    result = call(app, "get_exam_seats")

    assert result.is_error
    assert "**Error `service_closed`:**" in text(result)
    assert "Exam seats are not available yet." in text(result)


def test_the_result_is_cached_for_an_hour_and_refresh_reads_again(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    cache = MemoryCache()
    app = server(fake_cms, fake_portal, cache)
    serve(fake_portal, "empty")
    first = call(app, "get_exam_seats")
    serve(fake_portal, "several")

    cache.advance(timedelta(minutes=59))
    cached = call(app, "get_exam_seats")
    refreshed = call(app, "get_exam_seats", refresh=True)

    assert "_Cached" not in text(first)
    assert text(cached) == (
        f"## Exam seats\n\n{NO_SEATS}\n\n"
        "_Cached 59 min ago. Use refresh: true for a fresh copy._"
    )
    assert "Example Mathematics" in text(refreshed)
    assert "_Cached" not in text(refreshed)
    assert seat_requests(fake_portal) == 2

    cache.advance(EXAM_SEATS_TTL)
    expired = call(app, "get_exam_seats")

    assert "_Cached" not in text(expired)
    assert seat_requests(fake_portal) == 3


def test_errors_are_not_cached(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    cache = MemoryCache()
    app = server(fake_cms, fake_portal, cache)
    serve(fake_portal, "layout_changed")
    assert call(app, "get_exam_seats").is_error

    serve(fake_portal, "several")
    result = call(app, "get_exam_seats")

    assert not result.is_error
    assert "_Cached" not in text(result)
    assert seat_requests(fake_portal) == 2
