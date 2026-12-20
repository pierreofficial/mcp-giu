"""`get_pending_evaluations` (T094): the evaluation pages on the fake portal."""

from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH, FakePortal
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.portal_evaluations import (
    COURSE_PATH,
    STAFF_PATH,
    parse_pending_courses,
    parse_pending_staff,
)
from giu_cms_mcp.portal.allow_list import (
    PORTAL_HOST,
    BlockedPortalRequestError,
    check_request,
)
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "portal" / "evaluations"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]
CLOSED = "/WWW/SystemMessage.aspx?err=Evaluation+is+closed%0Auntil+week+12."
CLOSED_REASON = "Evaluation is closed until week 12."
STAFF = ["Dr. Example Lecturer", "Eng. Sample Assistant", "Prof. Fake | Teacher"]
COURSES = ["CSEN 401 Example Programming Lab", "MATH 103 Fake Mathematics I"]
TRANSCRIPT_LOCKED = "transcript locked until every staff evaluation is done"
CACHED_5_MIN = "_Cached 5 min ago. Use refresh: true for a fresh copy._"


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def serve(portal: FakePortal, staff: str | None, courses: str | None) -> None:
    """Serve the two pages from fixtures; `None` means the page is closed."""
    for path, name in ((STAFF_PATH, staff), (COURSE_PATH, courses)):
        portal.pages[path] = (
            redirect_to(CLOSED) if name is None else Page(body=fixture(name))
        )


def server(portal: FakePortal, cache: MemoryCache | None = None) -> GiuServer:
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
                credentials.username, credentials.nt_hash, transport=FakeCms(b"")
            )

        def portal_client(credentials: CmsCredentials) -> PortalClient:
            return PortalClient(
                credentials.username,
                credentials.nt_hash,
                transport=portal,
                kill_switch=KillSwitch(),
                portal_kill_switch=PortalKillSwitch(),
            )

        return SessionPool(
            source, client_factory=cms, portal_client_factory=portal_client
        )

    return create_dev_server(
        settings, pool_factory=pool_factory, cache=cache or MemoryCache()
    )


def pending(portal: FakePortal, **arguments: object) -> str:
    result = call(server(portal), "get_pending_evaluations", **arguments)
    assert not result.is_error, text(result)
    return text(result)


# Parser ----------------------------------------------------------------------


def test_parses_pending_staff_and_courses_in_portal_order() -> None:
    assert list(parse_pending_staff(fixture("staff_pending"))) == STAFF
    assert list(parse_pending_courses(fixture("course_pending"))) == COURSES


def test_parses_a_placeholder_only_dropdown_as_nothing_pending() -> None:
    assert parse_pending_staff(fixture("staff_none")) == ()
    assert parse_pending_courses(fixture("course_none")) == ()


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><p>Evaluate Staff</p></body></html>",
        fixture("staff_pending").replace("stfIdLst", "staffList"),
        fixture("staff_pending").replace("<option", "<p").replace("</option>", ""),
        fixture("staff_pending").replace(
            'value="">Choose Staff Member', 'value="1">Choose Staff Member'
        ),
        fixture("staff_pending").replace('value="10002"', 'value=""'),
        fixture("staff_pending").replace(">Dr. Example Lecturer<", "> <"),
    ],
    ids=[
        "no-dropdown",
        "renamed",
        "no-options",
        "no-placeholder",
        "no-value",
        "no-name",
    ],
)
def test_a_changed_staff_page_is_layout_changed(html: str) -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_pending_staff(html)
    assert raised.value.page == "evaluate staff"


def test_the_course_parser_does_not_read_the_staff_page() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_pending_courses(fixture("staff_pending"))
    assert raised.value.page == "evaluate course"


# Tool ------------------------------------------------------------------------


def test_lists_pending_staff_and_courses(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_pending", "course_pending")

    reply = pending(fake_portal)

    assert reply.startswith("## Pending evaluations")
    assert "### Staff evaluations (3 pending)" in reply
    assert "### Course evaluations (2 pending)" in reply
    for name in [*STAFF[:2], *COURSES]:
        assert f"| {name} |" in reply
    assert "| Prof. Fake \\| Teacher |" in reply
    assert TRANSCRIPT_LOCKED in reply
    assert reply.endswith("this server only reads them.")
    assert fake_portal.paths() == [*BOOTSTRAP, STAFF_PATH, COURSE_PATH]


def test_only_courses_pending_does_not_mention_the_transcript(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, "staff_none", "course_pending")

    reply = pending(fake_portal)

    assert "No staff evaluations pending." in reply
    assert "### Course evaluations (2 pending)" in reply
    assert "transcript" not in reply


def test_nothing_pending(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_none", "course_none")

    reply = pending(fake_portal)

    assert reply == (
        "## Pending evaluations\n\n"
        "Nothing pending: every staff and course evaluation is done."
    )


def test_both_pages_closed_is_not_open_now_with_the_reason(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, None, None)

    reply = pending(fake_portal)

    assert reply == (
        "## Pending evaluations\n\n"
        "Evaluations are not open now, so there is nothing to evaluate.\n\n"
        f"The portal says: {CLOSED_REASON}"
    )
    assert fake_portal.paths() == [*BOOTSTRAP, STAFF_PATH, COURSE_PATH]


def test_one_page_closed_still_lists_the_other(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_pending", None)

    reply = pending(fake_portal)

    assert "### Staff evaluations (3 pending)" in reply
    assert f"Course evaluations are not open now. The portal says: {CLOSED_REASON}" in (
        reply
    )


def test_a_closed_reason_is_escaped(fake_portal: FakePortal) -> None:
    query = urlencode({"err": "Closed *until* <b>week 12</b>"})
    fake_portal.pages[STAFF_PATH] = redirect_to(f"/WWW/SystemMessage.aspx?{query}")
    fake_portal.pages[COURSE_PATH] = redirect_to(f"/WWW/SystemMessage.aspx?{query}")

    reply = pending(fake_portal)

    assert "The portal says: Closed \\*until\\* \\<b>week 12\\</b>" in reply


def test_a_changed_page_is_a_layout_changed_error(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_pending", "course_pending")
    fake_portal.pages[COURSE_PATH] = Page(body="<html><body>new page</body></html>")

    result = call(server(fake_portal), "get_pending_evaluations")

    assert result.is_error
    assert "**Error `layout_changed`:** The portal page changed" in text(result)


def test_the_result_is_cached_and_refresh_reads_again(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_pending", "course_none")
    cache = MemoryCache()
    tools = server(fake_portal, cache)

    first = text(call(tools, "get_pending_evaluations"))
    cache.advance(timedelta(minutes=5))
    serve(fake_portal, "staff_none", "course_none")
    second = text(call(tools, "get_pending_evaluations"))

    assert second == f"{first}\n\n{CACHED_5_MIN}"
    assert fake_portal.paths().count(STAFF_PATH) == 1

    fresh = text(call(tools, "get_pending_evaluations", refresh=True))
    assert "Nothing pending" in fresh
    assert fake_portal.paths().count(STAFF_PATH) == 2

    cache.advance(timedelta(minutes=16))
    serve(fake_portal, "staff_pending", "course_none")
    expired = text(call(tools, "get_pending_evaluations"))
    assert "### Staff evaluations (3 pending)" in expired
    assert fake_portal.paths().count(STAFF_PATH) == 3


@pytest.mark.parametrize("pages", [(None, None), ("staff_pending", None)])
def test_a_closed_page_is_not_cached(
    fake_portal: FakePortal, pages: tuple[str | None, str | None]
) -> None:
    serve(fake_portal, *pages)
    cache = MemoryCache()
    tools = server(fake_portal, cache)

    call(tools, "get_pending_evaluations")
    call(tools, "get_pending_evaluations")

    assert cache.entries == {}
    assert fake_portal.paths().count(STAFF_PATH) == 2


def test_an_error_is_not_cached(fake_portal: FakePortal) -> None:
    serve(fake_portal, "staff_pending", "course_pending")
    fake_portal.pages[STAFF_PATH] = Page(body="<html></html>")
    cache = MemoryCache()
    tools = server(fake_portal, cache)

    assert call(tools, "get_pending_evaluations").is_error
    serve(fake_portal, "staff_pending", "course_pending")
    reply = text(call(tools, "get_pending_evaluations"))

    assert "### Staff evaluations (3 pending)" in reply
    assert "Cached" not in reply


@pytest.mark.parametrize("path", [STAFF_PATH, COURSE_PATH])
def test_opening_or_submitting_an_evaluation_is_blocked(path: str) -> None:
    url = f"https://{PORTAL_HOST}{path}"
    check_request("GET", url)
    select = "stfIdLst" if path == STAFF_PATH else "crsIdLst"
    postback = urlencode(
        {
            "__EVENTTARGET": f"ctl00$ContentPlaceHolder1${select}",
            "__VIEWSTATE": "fake",
            f"ctl00$ContentPlaceHolder1${select}": "10001",
        }
    )
    with pytest.raises(BlockedPortalRequestError):
        check_request("POST", url, body=postback)
