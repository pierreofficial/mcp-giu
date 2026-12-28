"""The midterm results page parser and `get_midterm_results` (T093): synthetic
portal pages, fake portal, grade access in memory."""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH, FakePortal
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, load_grade_access, load_settings
from giu_cms_mcp.dev import DEV_CACHE_USER_ID, DEV_USER_ID, create_dev_server
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.midterm_results import (
    MIDTERM_RESULTS_PATH,
    MidtermResult,
    parse_midterm_results,
)
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.grade_access import (
    GRADES_TTL,
    MIDTERM_RESULTS_KEY,
    LocalGradeAccess,
)
from giu_cms_mcp.tools.grades import (
    GRADE_ACCESS_OFF,
    NO_MIDTERM_RESULTS,
    SEE_WEIGHTS,
    format_midterm_results,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "portal" / "midterm_results"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]
CLOSED = "/WWW/SystemMessage.aspx?err=Grades+are+not+available+now."


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


class Access:
    """Grade access in memory: the users who turned it on; records each check."""

    def __init__(self, *users: str) -> None:
        self.users = set(users)
        self.checked: list[str] = []

    def has_grade_access(self, user_id: str) -> bool:
        self.checked.append(user_id)
        return user_id in self.users


ON = Access(DEV_USER_ID)


def server(
    fake_portal: FakePortal,
    *,
    grade_access: Access | None = None,
    cache: MemoryCache | None = None,
) -> GiuServer:
    """A dev server whose portal is `fake_portal` and whose CMS is never used."""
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

        def portal(credentials: CmsCredentials) -> PortalClient:
            return PortalClient(
                credentials.username,
                credentials.nt_hash,
                transport=fake_portal,
                kill_switch=KillSwitch(),
                portal_kill_switch=PortalKillSwitch(),
            )

        return SessionPool(source, client_factory=cms, portal_client_factory=portal)

    return create_dev_server(
        settings,
        pool_factory=pool_factory,
        cache=cache,
        grade_access=grade_access,
    )


# Parser ----------------------------------------------------------------------


def test_parses_every_course_in_the_portals_order() -> None:
    assert parse_midterm_results(fixture("results")) == [
        MidtermResult(
            "FAKE 101 - Introduction to Fake Studies - Fake Faculty - Winter 2026",
            Decimal("87.5000"),
        ),
        MidtermResult(
            "FAKE 202 - Applied Make-Believe & Pretend Methods - Fake Faculty - "
            "Winter 2026",
            Decimal("92.125"),
        ),
        MidtermResult(
            "FAKE 303 - Imaginary *Systems* - Fake Faculty - Winter 2026",
            Decimal("100.0000"),
        ),
    ]


@pytest.mark.parametrize("name", ["header_only", "no_courses"])
def test_a_page_without_results_is_empty(name: str) -> None:
    assert parse_midterm_results(fixture(name)) == []


@pytest.mark.parametrize(
    "change",
    [
        lambda html: fixture("changed"),
        # The table is gone while courses are listed.
        lambda html: html.replace("ContentPlaceHolder1_midDg", "midtermGrid"),
        # A row lost a cell.
        lambda html: html.replace("<td>92.125</td>", ""),
        # A percentage that isn't a number.
        lambda html: html.replace("92.125", "A+"),
        lambda html: html.replace("92.125", "NaN"),
        lambda html: html.replace("92.125", "٩٢"),
        # An empty course.
        lambda html: html.replace(
            "FAKE 303 - Imaginary *Systems* - Fake Faculty - Winter 2026", " "
        ),
        lambda html: "<html><body><p>Something else</p></body></html>",
    ],
)
def test_a_changed_page_is_a_layout_change(change: Callable[[str], str]) -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_midterm_results(change(fixture("results")))
    assert raised.value.page == "portal midterm results"
    assert "FAKE" not in str(raised.value)


def test_an_empty_percentage_is_not_published_and_a_percent_sign_is_accepted() -> None:
    html = fixture("results").replace("87.5000", "").replace("92.125", "92.125 %")
    results = parse_midterm_results(html)
    assert [r.percentage for r in results] == [None, Decimal("92.125"), Decimal(100)]


def test_percentages_are_rounded_to_two_decimals_without_trailing_zeros() -> None:
    output = format_midterm_results(
        [
            MidtermResult("A *course*", Decimal("87.5000")),
            MidtermResult("B", Decimal("92.125")),
            MidtermResult("C", Decimal("100.0000")),
            MidtermResult("D", Decimal("66.6667")),
            MidtermResult("E", None),
        ]
    )
    assert output.splitlines()[2:] == [
        r"- A \*course\*: 87.5%",
        "- B: 92.12%",
        "- C: 100%",
        "- D: 66.67%",
        "- E: not published yet",
        "",
        SEE_WEIGHTS,
    ]


# Tool ------------------------------------------------------------------------


@pytest.mark.parametrize("grade_access", [None, Access(), Access("someone-else")])
def test_with_grade_access_off_nothing_is_read(
    fake_portal: FakePortal, grade_access: Access | None
) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("results"))
    cache = MemoryCache()
    cache.put(DEV_USER_ID, MIDTERM_RESULTS_KEY, [], GRADES_TTL)

    result = call(
        server(fake_portal, grade_access=grade_access, cache=cache),
        "get_midterm_results",
    )

    # A normal result saying how to turn it on, not an error.
    assert not result.is_error
    assert text(result) == GRADE_ACCESS_OFF
    assert fake_portal.requests == []


def test_lists_every_course_with_its_percentage(fake_portal: FakePortal) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("results"))
    access = Access(DEV_USER_ID)

    result = call(server(fake_portal, grade_access=access), "get_midterm_results")

    assert not result.is_error
    assert text(result) == (
        "## Midterm results\n\n"
        "- FAKE 101 - Introduction to Fake Studies - Fake Faculty - Winter 2026: 87.5%\n"
        "- FAKE 202 - Applied Make-Believe & Pretend Methods - Fake Faculty - "
        "Winter 2026: 92.12%\n"
        "- FAKE 303 - Imaginary \\*Systems\\* - Fake Faculty - Winter 2026: 100%\n\n"
        "To calculate a course's result, get its grade weights first: "
        '`outline(course, task="grades")`.'
    )
    assert access.checked == [DEV_USER_ID]
    assert fake_portal.paths() == [*BOOTSTRAP, MIDTERM_RESULTS_PATH]
    assert all(r.method == "GET" for r in fake_portal.requests)


def test_no_results_yet_says_so(fake_portal: FakePortal) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("header_only"))

    result = call(server(fake_portal, grade_access=ON), "get_midterm_results")

    assert not result.is_error
    assert text(result) == f"## Midterm results\n\n{NO_MIDTERM_RESULTS}"


def test_results_are_cached_for_thirty_minutes_and_refresh_reads_again(
    fake_portal: FakePortal,
) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("results"))
    cache = MemoryCache()
    s = server(fake_portal, grade_access=ON, cache=cache)

    first = text(call(s, "get_midterm_results"))
    cache.advance(timedelta(minutes=29))
    second = text(call(s, "get_midterm_results"))
    assert fake_portal.paths().count(MIDTERM_RESULTS_PATH) == 1
    assert second.startswith(first)
    assert "_Cached 29 min ago." in second

    cache.advance(timedelta(minutes=2))
    third = text(call(s, "get_midterm_results"))
    assert third == first
    refreshed = text(call(s, "get_midterm_results", refresh=True))
    assert refreshed == first
    assert fake_portal.paths().count(MIDTERM_RESULTS_PATH) == 3
    assert list(cache.entries) == [(DEV_USER_ID, MIDTERM_RESULTS_KEY)]


def test_a_cached_result_is_not_shown_once_access_is_off(
    fake_portal: FakePortal,
) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("results"))
    cache = MemoryCache()
    access = Access(DEV_USER_ID)
    s = server(fake_portal, grade_access=access, cache=cache)
    call(s, "get_midterm_results")

    access.users.clear()
    assert text(call(s, "get_midterm_results")) == GRADE_ACCESS_OFF


def test_a_changed_page_is_layout_changed_and_not_cached(
    fake_portal: FakePortal,
) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = Page(body=fixture("changed"))
    cache = MemoryCache()

    result = call(
        server(fake_portal, grade_access=ON, cache=cache), "get_midterm_results"
    )

    assert result.is_error
    assert text(result).startswith(
        "Error executing tool get_midterm_results: **Error `layout_changed`:**"
    )
    assert "FAKE" not in text(result)
    assert cache.entries == {}


def test_a_closed_service_says_why(fake_portal: FakePortal) -> None:
    fake_portal.pages[MIDTERM_RESULTS_PATH] = redirect_to(CLOSED)

    result = call(server(fake_portal, grade_access=ON), "get_midterm_results")

    assert result.is_error
    assert "**Error `service_closed`:**" in text(result)
    assert "Grades are not available now." in text(result)


# Dev mode --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "on"),
    [(None, False), ("", False), ("0", False), ("1", True), ("true", True)],
)
def test_dev_grade_access_is_off_unless_set(value: str | None, on: bool) -> None:
    environ = {} if value is None else {"GIU_GRADE_ACCESS": value}
    assert load_grade_access(environ) is on


def test_a_bad_dev_grade_access_value_is_a_config_error() -> None:
    with pytest.raises(ConfigError):
        load_grade_access({"GIU_GRADE_ACCESS": "maybe"})


@pytest.mark.parametrize("on", [False, True])
def test_local_grade_access_without_a_database(on: bool) -> None:
    access = LocalGradeAccess(None, local_user=DEV_CACHE_USER_ID, on=on)
    assert access.has_grade_access(DEV_USER_ID) is on
