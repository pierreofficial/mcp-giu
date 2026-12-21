"""The previous-semester grades parser and `get_previous_semester_grades` (T100):
the fake portal's synthetic previous-semester page, grade access in memory."""

import dataclasses
from collections.abc import Callable
from datetime import timedelta

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    AcceptedPostback,
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
    FakeSeason,
)
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import DEV_USER_ID, create_dev_server
from giu_cms_mcp.parsers.course_grades import GradeItem
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.previous_semester import (
    COURSE_TARGET,
    PREVIOUS_SEMESTER_PATH,
    SEASON_TARGET,
    parse_course_grades,
    parse_season_page,
)
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.grade_access import GRADES_KEY_PREFIX, GRADES_TTL
from giu_cms_mcp.tools.grades import GRADE_ACCESS_OFF
from giu_cms_mcp.tools.previous_semester import NO_COURSES, NO_GRADES

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

TOOL = "get_previous_semester_grades"
BOOTSTRAP = [("GET", "/"), ("GET", PORTAL_DEFAULT_PATH), ("GET", PORTAL_HOME_PATH)]
GET = ("GET", PREVIOUS_SEMESTER_PATH)
POST = ("POST", PREVIOUS_SEMESTER_PATH)
CLOSED = "/WWW/SystemMessage.aspx?err=Grades+are+not+available+now."


def seasons() -> list[FakeSeason]:
    return [
        FakeSeason(
            "61",
            "Winter 2025",
            [
                FakeGradeCourse(
                    "8001",
                    "FAK-OLD01.Fake History",
                    "75.5000",
                    [
                        FakeGradeRow("Quiz", "Quiz 1", "7 / 10", "Fake Lecturer Two"),
                        FakeGradeRow(
                            "Assignment", "Assignment *1*", "18 / 20", "Fake TA One"
                        ),
                    ],
                ),
                FakeGradeCourse("8002", "FAK-OLD02.Fake History of Art", None, []),
                FakeGradeCourse("8003", "FAK-OLD03.Fake Geography", "60", []),
            ],
        ),
        FakeSeason("62", "Summer 2025", []),
        FakeSeason("55", "Winter 2024", []),
    ]


class Access:
    """Grade access in memory: the users who turned it on."""

    def __init__(self, *users: str) -> None:
        self.users = set(users)

    def has_grade_access(self, user_id: str) -> bool:
        return user_id in self.users


def server(
    fake_portal: FakePortal,
    *,
    grade_access: Access | None = None,
    cache: MemoryCache | None = None,
) -> GiuServer:
    """A dev server whose portal is `fake_portal`, serving `seasons()`."""
    fake_portal.serve_detail_pages(FakeDetailData(seasons=seasons()))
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
        grade_access=Access(DEV_USER_ID) if grade_access is None else grade_access,
    )


def error(result_text: str, code: str) -> str:
    prefix = f"Error executing tool {TOOL}: **Error `{code}`:** "
    assert result_text.startswith(prefix)
    return result_text.removeprefix(prefix)


# Parser ----------------------------------------------------------------------


def page(fake_portal: FakePortal, *steps: tuple[str, str]) -> str:
    """The fake's previous-semester page after posting `steps`, read directly."""
    fake_portal.serve_detail_pages(FakeDetailData(seasons=seasons()))
    client = PortalClient(
        Secret(FAKE_USERNAME),
        nt_hash_from_password(Secret(FAKE_PASSWORD)),
        transport=fake_portal,
        kill_switch=KillSwitch(),
        portal_kill_switch=PortalKillSwitch(),
    )
    if not steps:
        return client.get(PREVIOUS_SEMESTER_PATH).text
    return client.select_steps(PREVIOUS_SEMESTER_PATH, steps).text


def test_parses_a_seasons_courses_and_midterms(fake_portal: FakePortal) -> None:
    parsed = parse_season_page(page(fake_portal, (SEASON_TARGET, "61")), "61")
    assert parsed.courses == [
        "FAK-OLD01.Fake History",
        "FAK-OLD02.Fake History of Art",
        "FAK-OLD03.Fake Geography",
    ]
    assert [(m.course, str(m.percentage)) for m in parsed.midterms] == [
        ("FAK-OLD01.Fake History - Fake Faculty", "75.5000"),
        ("FAK-OLD03.Fake Geography - Fake Faculty", "60"),
    ]


def test_parses_a_courses_grade_table(fake_portal: FakePortal) -> None:
    html = page(fake_portal, (SEASON_TARGET, "61"), (COURSE_TARGET, "8001"))
    assert parse_course_grades(html, "8001") == [
        GradeItem("Quiz", "Quiz 1", "7 / 10", "Fake Lecturer Two"),
        GradeItem("Assignment", "Assignment *1*", "18 / 20", "Fake TA One"),
    ]


def test_a_grade_table_with_only_its_header_is_empty(fake_portal: FakePortal) -> None:
    html = page(fake_portal, (SEASON_TARGET, "61"), (COURSE_TARGET, "8002"))
    assert parse_course_grades(html, "8002") == []


@pytest.mark.parametrize(
    "change",
    [
        lambda html: html.replace("ContentPlaceHolder1_nttTr", "otherRow"),
        lambda html: html.replace("<strong>Element Name</strong>", "Item"),
        lambda html: html.replace("<td>Fake TA One</td>", ""),
        lambda html: html.replace("<td>Quiz</td><td>Quiz 1</td>", "<td></td><td></td>"),
        lambda html: html.replace(
            " selected=\"selected\" value='8001'", " value='8001'"
        ),
        lambda html: html.replace("ctl00$ContentPlaceHolder1$smCrsLst", "renamed"),
        lambda html: "<html><body><p>Something else</p></body></html>",
    ],
)
def test_a_changed_course_page_is_a_layout_change(
    fake_portal: FakePortal, change: Callable[[str], str]
) -> None:
    html = page(fake_portal, (SEASON_TARGET, "61"), (COURSE_TARGET, "8001"))
    with pytest.raises(LayoutChanged) as raised:
        parse_course_grades(change(html), "8001")
    assert raised.value.page == "portal previous semester grades"


@pytest.mark.parametrize(
    "change",
    [
        # Another season shown as chosen.
        lambda html: html.replace(" selected=\"selected\" value='61'", " value='61'"),
        lambda html: html.replace("ctl00$ContentPlaceHolder1$smCrsLst", "renamed"),
        lambda html: html.replace("<td style='font-weight:bold;'>60</td>", ""),
        lambda html: html.replace("75.5000", "A+"),
    ],
)
def test_a_changed_season_page_is_a_layout_change(
    fake_portal: FakePortal, change: Callable[[str], str]
) -> None:
    html = page(fake_portal, (SEASON_TARGET, "61"))
    with pytest.raises(LayoutChanged) as raised:
        parse_season_page(change(html), "61")
    assert raised.value.page == "portal previous semester grades"


def test_a_season_page_without_the_midterm_table_still_lists_courses(
    fake_portal: FakePortal,
) -> None:
    html = page(fake_portal, (SEASON_TARGET, "61"))
    parsed = parse_season_page(html.replace("ContentPlaceHolder1_midDg", "x"), "61")
    assert len(parsed.courses) == 3
    assert parsed.midterms == []


# Tool ------------------------------------------------------------------------


@pytest.mark.parametrize("grade_access", [Access(), Access("someone-else")])
def test_with_grade_access_off_nothing_is_read(
    fake_portal: FakePortal, grade_access: Access
) -> None:
    cache = MemoryCache()
    key = f"{GRADES_KEY_PREFIX}previous-semester:winter 2025"
    cache.put(DEV_USER_ID, key, {}, GRADES_TTL)

    result = call(
        server(fake_portal, grade_access=grade_access, cache=cache),
        TOOL,
        season="Winter 2025",
        course="history",
    )

    assert not result.is_error
    assert text(result) == GRADE_ACCESS_OFF
    assert fake_portal.requests == []


def test_a_season_lists_its_courses_and_midterms(fake_portal: FakePortal) -> None:
    result = call(server(fake_portal), TOOL, season="winter 2025")

    assert not result.is_error
    assert text(result) == (
        "## Previous semester: Winter 2025\n\n"
        "Courses:\n"
        "- FAK-OLD01.Fake History\n"
        "- FAK-OLD02.Fake History of Art\n"
        "- FAK-OLD03.Fake Geography\n\n"
        "### Midterm results\n\n"
        "- FAK-OLD01.Fake History - Fake Faculty: 75.5%\n"
        "- FAK-OLD03.Fake Geography - Fake Faculty: 60%\n\n"
        "For a course's grades, call `get_previous_semester_grades(season=\"Winter "
        '2025", course="FAK-OLD01.Fake History")` with the course you want.'
    )
    # The GET and the season postback only.
    assert fake_portal.methods() == [*BOOTSTRAP, GET, POST]
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(PREVIOUS_SEMESTER_PATH, SEASON_TARGET, "61")
    ]
    assert fake_portal.rejected_postbacks == []


def test_a_course_shows_its_grades_with_the_two_postbacks_in_order(
    fake_portal: FakePortal,
) -> None:
    result = call(
        server(fake_portal), TOOL, season="Winter 2025", course="Fake History"
    )

    assert not result.is_error
    assert text(result) == (
        "## Grades: FAK-OLD01.Fake History (Winter 2025)\n\n"
        "| Quiz/Assignment | Element Name | Grade | Prof./Lecturer/TA |\n"
        "|---|---|---|---|\n"
        "| Quiz | Quiz 1 | 7 / 10 | Fake Lecturer Two |\n"
        r"| Assignment | Assignment \*1\* | 18 / 20 | Fake TA One |"
    )
    assert fake_portal.methods() == [*BOOTSTRAP, GET, POST, POST]
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(PREVIOUS_SEMESTER_PATH, SEASON_TARGET, "61"),
        AcceptedPostback(PREVIOUS_SEMESTER_PATH, COURSE_TARGET, "8001"),
    ]
    assert fake_portal.rejected_postbacks == []


@pytest.mark.parametrize(
    ("course", "value"),
    [
        ("FAK-OLD01.Fake History", "8001"),
        ("fak old01", "8001"),
        ("FAKOLD02", "8002"),
        ("fake history", "8001"),
        ("geography", "8003"),
        ("of art", "8002"),
    ],
)
def test_a_course_matches_by_text_code_name_or_part(
    fake_portal: FakePortal, course: str, value: str
) -> None:
    result = call(server(fake_portal), TOOL, season="Winter 2025", course=course)

    assert not result.is_error, text(result)
    assert fake_portal.accepted_postbacks[-1].value == value


def test_a_course_without_grades_says_so(fake_portal: FakePortal) -> None:
    result = call(server(fake_portal), TOOL, season="Winter 2025", course="art")

    assert not result.is_error
    assert text(result) == (
        f"## Grades: FAK-OLD02.Fake History of Art (Winter 2025)\n\n{NO_GRADES}"
    )


def test_a_season_without_courses_says_so(fake_portal: FakePortal) -> None:
    result = call(server(fake_portal), TOOL, season="Summer")

    assert not result.is_error
    assert text(result) == f"## Previous semester: Summer 2025\n\n{NO_COURSES}"


def test_an_unknown_season_lists_the_seasons_without_posting(
    fake_portal: FakePortal,
) -> None:
    result = call(server(fake_portal), TOOL, season="Spring 2019", course="history")

    assert result.is_error
    assert error(text(result), "not_found") == (
        "No season on the student portal's previous-semester grades page matches "
        "`Spring 2019`. The seasons offered:\n\n"
        "- Winter 2025\n- Summer 2025\n- Winter 2024"
    )
    assert fake_portal.methods() == [*BOOTSTRAP, GET]
    assert fake_portal.accepted_postbacks == []


def test_an_ambiguous_season_lists_the_matches_without_posting(
    fake_portal: FakePortal,
) -> None:
    result = call(server(fake_portal), TOOL, season="2025")

    assert result.is_error
    assert error(text(result), "ambiguous") == (
        "`2025` matches 2 seasons, so none was picked. Ask which one is meant, "
        "then call again with its name as season:\n\n- Winter 2025\n- Summer 2025"
    )
    assert fake_portal.methods() == [*BOOTSTRAP, GET]


def test_an_unknown_course_lists_the_seasons_courses(fake_portal: FakePortal) -> None:
    result = call(server(fake_portal), TOOL, season="Winter 2025", course="Physics")

    assert result.is_error
    assert error(text(result), "not_found") == (
        "No course in Winter 2025 matches `Physics`. The courses offered:\n\n"
        "- FAK-OLD01.Fake History\n- FAK-OLD02.Fake History of Art\n"
        "- FAK-OLD03.Fake Geography"
    )
    # The season was posted to fill the course list; the course never was.
    assert fake_portal.methods() == [*BOOTSTRAP, GET, POST]
    assert [p.target for p in fake_portal.accepted_postbacks] == [SEASON_TARGET]


def test_an_ambiguous_course_lists_the_matches(fake_portal: FakePortal) -> None:
    result = call(server(fake_portal), TOOL, season="Winter 2025", course="history")

    assert result.is_error
    assert error(text(result), "ambiguous").startswith(
        "`history` matches 2 courses, so none was picked."
    )
    assert "- FAK-OLD01.Fake History\n- FAK-OLD02.Fake History of Art" in text(result)
    assert [p.target for p in fake_portal.accepted_postbacks] == [SEASON_TARGET]


def test_a_course_in_a_season_without_courses_is_not_found(
    fake_portal: FakePortal,
) -> None:
    result = call(server(fake_portal), TOOL, season="Summer 2025", course="history")

    assert error(text(result), "not_found") == (
        "The portal lists no courses in Summer 2025."
    )


@pytest.mark.parametrize("season", ["", "   ", "--", "x" * 101])
def test_an_empty_or_overlong_argument_is_not_found_and_reads_nothing(
    fake_portal: FakePortal, season: str
) -> None:
    result = call(server(fake_portal), TOOL, season=season)

    error(text(result), "not_found")
    assert fake_portal.requests == []


def test_results_are_cached_per_season_and_course_and_refresh_reads_again(
    fake_portal: FakePortal,
) -> None:
    cache = MemoryCache()
    s = server(fake_portal, cache=cache)

    first = text(call(s, TOOL, season="Winter 2025", course="Fake History"))
    cache.advance(timedelta(minutes=29))
    # The same arguments, written differently.
    second = text(call(s, TOOL, season="winter-2025", course="fake  HISTORY"))
    assert second.startswith(first)
    assert "_Cached 29 min ago." in second
    assert len(fake_portal.accepted_postbacks) == 2

    call(s, TOOL, season="Winter 2025")
    assert len(fake_portal.accepted_postbacks) == 3

    cache.advance(timedelta(minutes=2))
    assert text(call(s, TOOL, season="Winter 2025", course="Fake History")) == first
    refreshed = call(s, TOOL, season="Winter 2025", course="Fake History", refresh=True)
    assert text(refreshed) == first
    assert len(fake_portal.accepted_postbacks) == 7
    assert sorted(key for _, key in cache.entries) == [
        "grades:previous-semester:winter 2025",
        "grades:previous-semester:winter 2025:fake history",
    ]
    assert all(user == DEV_USER_ID for user, _ in cache.entries)


def test_a_cached_result_is_not_shown_once_access_is_off(
    fake_portal: FakePortal,
) -> None:
    access = Access(DEV_USER_ID)
    s = server(fake_portal, grade_access=access, cache=MemoryCache())
    call(s, TOOL, season="Winter 2025")

    access.users.clear()
    assert text(call(s, TOOL, season="Winter 2025")) == GRADE_ACCESS_OFF


def test_a_changed_page_is_layout_changed_and_not_cached(
    fake_portal: FakePortal,
) -> None:
    cache = MemoryCache()
    s = server(fake_portal, cache=cache)
    original = fake_portal.handlers[PREVIOUS_SEMESTER_PATH]

    # The grade table's Grade header was renamed.
    def changed(request: requests.PreparedRequest) -> Page:
        answer = original(request)
        assert isinstance(answer.body, str)
        return dataclasses.replace(
            answer, body=answer.body.replace("<strong>Grade</strong>", "Mark")
        )

    fake_portal.handlers[PREVIOUS_SEMESTER_PATH] = changed

    result = call(s, TOOL, season="Winter 2025", course="Fake History")

    assert result.is_error
    error(text(result), "layout_changed")
    assert "Fake" not in text(result)
    assert cache.entries == {}


def test_a_closed_service_says_why(fake_portal: FakePortal) -> None:
    s = server(fake_portal)
    del fake_portal.handlers[PREVIOUS_SEMESTER_PATH]
    fake_portal.pages[PREVIOUS_SEMESTER_PATH] = redirect_to(CLOSED)

    result = call(s, TOOL, season="Winter 2025")

    assert "Grades are not available now." in error(text(result), "service_closed")
    assert fake_portal.accepted_postbacks == []
