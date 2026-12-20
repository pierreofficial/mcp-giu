"""`get_attendance_warnings` (T091): the parser, the output and the tool on a fake portal."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_portal import FakePortal
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.attendance_warnings import (
    ATTENDANCE_WARNINGS_PATH,
    AttendanceWarning,
    parse_attendance_warnings,
)
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools.attendance_warnings import (
    ATTENDANCE_WARNINGS_TTL,
    FACULTY,
    NO_WARNINGS,
    UPDATE_NOTE,
    format_attendance_warnings,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "portal" / "attendance"
SEASON = "Winter 2026 FAK-UG-Settings"

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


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


def serve(fake_portal: FakePortal, html: str) -> None:
    fake_portal.pages[ATTENDANCE_WARNINGS_PATH] = Page(body=html)


def page_reads(fake_portal: FakePortal) -> int:
    return fake_portal.paths().count(ATTENDANCE_WARNINGS_PATH)


# Parser -----------------------------------------------------------------------


def test_each_row_is_a_warning_with_its_level() -> None:
    assert parse_attendance_warnings(fixture("levels")) == [
        AttendanceWarning(SEASON, "FAKE 101", "Fake Course One", 1),
        AttendanceWarning(SEASON, "FAKE 202", "Fake Lab & Studio", 2),
        AttendanceWarning(SEASON, "FAKE 303", "Fake Course Three", 3),
    ]


def test_a_table_with_only_its_header_is_no_warnings() -> None:
    assert parse_attendance_warnings(fixture("none")) == []


def test_no_table_with_a_no_warnings_message_is_no_warnings() -> None:
    html = fixture("none").replace('id="DG_AbsenceReport"', "")
    html = html.replace("<strong></strong>", "<strong>No warnings</strong>")
    assert parse_attendance_warnings(html) == []


def test_columns_are_found_by_header_text() -> None:
    html = (
        "<table id='DG_AbsenceReport'>"
        "<tr><td>AbsenceLevel</td><td>Name</td><td>Code</td><td>SettingsTitle</td></tr>"
        "<tr><td>2</td><td>Fake Course</td><td>FAKE 404</td><td>Spring 2027</td></tr>"
        "</table>"
    )
    assert parse_attendance_warnings(html) == [
        AttendanceWarning("Spring 2027", "FAKE 404", "Fake Course", 2)
    ]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            lambda h: h.replace("DG_AbsenceReport", "DG_Other"), id="no table"
        ),
        pytest.param(lambda h: h.replace(">AbsenceLevel<", ">Level<"), id="column"),
        pytest.param(lambda h: h.replace("<td>3</td>", "<td>three</td>"), id="level"),
        pytest.param(lambda h: h.replace("<td>FAKE 101</td>", ""), id="cells"),
        pytest.param(lambda h: h.replace("<td>FAKE 202</td>", "<td></td>"), id="code"),
    ],
)
def test_a_changed_layout_raises(change: Callable[[str], str]) -> None:
    with pytest.raises(LayoutChanged):
        parse_attendance_warnings(change(fixture("levels")))


# Output -----------------------------------------------------------------------


def test_levels_are_explained_under_the_season_heading() -> None:
    output = format_attendance_warnings(parse_attendance_warnings(fixture("levels")))
    table = (
        "| Code | Course | Level | Meaning |\n"
        "|---|---|---|---|\n"
        "| FAKE 101 | Fake Course One | 1 | First warning |\n"
        "| FAKE 202 | Fake Lab & Studio | 2 | Second warning |\n"
        "| FAKE 303 | Fake Course Three | 3 | Dropped from the course "
        "(more than 25% absence) |"
    )
    assert output == (
        f"## Attendance warnings \N{EN DASH} {SEASON}\n\n"
        f"{table}\n\n{FACULTY}\n\n{UPDATE_NOTE}"
    )


def test_different_seasons_get_a_column() -> None:
    output = format_attendance_warnings(
        [
            AttendanceWarning("Winter 2026", "FAKE 101", "Fake One", 1),
            AttendanceWarning("Spring 2027", "FAKE 202", "Fake Two", 4),
        ]
    )
    assert output.startswith("## Attendance warnings\n\n| Season | Code |")
    assert "| Winter 2026 | FAKE 101 | Fake One | 1 | First warning |" in output
    assert "| 4 | Level 4, not explained by the portal |" in output


def test_no_warnings_says_so() -> None:
    assert format_attendance_warnings([]) == (
        f"## Attendance warnings\n\n{NO_WARNINGS}\n\n{UPDATE_NOTE}"
    )


# Tool -------------------------------------------------------------------------


def test_the_tool_reads_the_portal_page(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    serve(fake_portal, fixture("levels"))
    result = call(server(fake_cms, fake_portal), "get_attendance_warnings")
    assert not result.is_error
    output = text(result)
    assert "| FAKE 303 | Fake Course Three | 3 | Dropped from the course" in output
    assert "Cached" not in output
    assert page_reads(fake_portal) == 1


def test_no_warnings_from_the_tool(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    serve(fake_portal, fixture("none"))
    result = call(server(fake_cms, fake_portal), "get_attendance_warnings")
    assert NO_WARNINGS in text(result)


def test_a_changed_layout_is_a_layout_changed_error(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    serve(fake_portal, "<html><body><p>Something else</p></body></html>")
    result = call(server(fake_cms, fake_portal), "get_attendance_warnings")
    assert result.is_error
    assert "layout_changed" in text(result)


def test_the_result_is_cached_and_refresh_reads_again(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    serve(fake_portal, fixture("levels"))
    call(tools, "get_attendance_warnings")

    serve(fake_portal, fixture("none"))
    cache.advance(timedelta(minutes=12))
    cached = text(call(tools, "get_attendance_warnings"))
    assert "FAKE 101" in cached
    assert cached.endswith("_Cached 12 min ago. Use refresh: true for a fresh copy._")
    assert page_reads(fake_portal) == 1

    fresh = text(call(tools, "get_attendance_warnings", refresh=True))
    assert NO_WARNINGS in fresh
    assert "Cached" not in fresh
    assert page_reads(fake_portal) == 2


def test_the_cache_expires_after_its_ttl(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    serve(fake_portal, fixture("levels"))
    call(tools, "get_attendance_warnings")
    cache.advance(ATTENDANCE_WARNINGS_TTL)
    call(tools, "get_attendance_warnings")
    assert page_reads(fake_portal) == 2


def test_errors_are_not_cached(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    serve(fake_portal, "<html><body></body></html>")
    assert call(tools, "get_attendance_warnings").is_error
    assert cache.entries == {}
    serve(fake_portal, fixture("levels"))
    assert "FAKE 101" in text(call(tools, "get_attendance_warnings"))
