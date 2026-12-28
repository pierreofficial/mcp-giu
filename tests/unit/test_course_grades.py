"""The course grades parser and `get_course_grades` (T097): synthetic pages from
the fake portal's recorded `CheckGrade_m.aspx` layout, grade access in memory."""

from collections.abc import Callable
from datetime import timedelta

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    COURSE_GRADES_PATH,
    COURSE_TARGET,
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    AcceptedPostback,
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
)
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import DEV_USER_ID, create_dev_server
from giu_cms_mcp.parsers.course_grades import GradeItem, parse_course_grades
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools.course_grades import (
    NO_COURSE_GRADES,
    course_grades_key,
    match_course_option,
)
from giu_cms_mcp.tools.grades import GRADE_ACCESS_OFF

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]
CLOSED = "/WWW/SystemMessage.aspx?err=Grades+are+not+available+now."
FAKE1 = "FAK-FAKE1.Introduction to Fake Studies"
FAKE2 = "FAK-FAKE2.Applied Make-Believe"
GET_PAGE = ("GET", COURSE_GRADES_PATH)
POST_PAGE = ("POST", COURSE_GRADES_PATH)
SEE_WEIGHTS = (
    "To calculate a result in this course, get its grade weights first: "
    '`outline(course="{}", task="grades")`.'
)
FAKE1_TABLE = (
    f"## Grades: {FAKE1}\n\n"
    "| Quiz/Assignment | Element Name | Grade | Prof./Lecturer/TA |\n"
    "|---|---|---|---|\n"
    "| Quiz | Quiz 1 | 8.5 / 10 | Fake Lecturer One |\n"
    "| Assignment | Assignment 1 | 18 / 20 | Fake TA One |\n\n"
    f"{SEE_WEIGHTS.format('FAK-FAKE1')}"
)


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
        settings, pool_factory=pool_factory, cache=cache, grade_access=grade_access
    )


def page(value: str | None, data: FakeDetailData | None = None) -> str:
    """The grades page the fake portal answers after choosing `value` (None: the GET)."""
    portal = FakePortal(b"")
    if data is not None:
        portal.detail = data
    target = COURSE_TARGET if value is not None else None
    body, _ = portal._course_grades(target, value, None)
    return body


def options(*labels: str) -> list[Option]:
    return [Option("", "Choose a Course")] + [
        Option(str(9001 + n), label) for n, label in enumerate(labels)
    ]


# Parser ----------------------------------------------------------------------


def test_parses_every_column_of_the_chosen_course() -> None:
    assert parse_course_grades(page("9001"), "9001") == [
        GradeItem("Quiz", "Quiz 1", "8.5 / 10", "Fake Lecturer One"),
        GradeItem("Assignment", "Assignment 1", "18 / 20", "Fake TA One"),
    ]


def test_a_course_without_rows_is_empty() -> None:
    assert parse_course_grades(page("9002"), "9002") == []


def test_columns_are_found_by_header_and_an_empty_grade_is_kept() -> None:
    html = page("9001").replace(
        "<td><strong>Quiz/Assignment</strong></td><td><strong>Element Name</strong></td>",
        "<td><strong>Element Name</strong></td><td><strong>Quiz/Assignment</strong></td>",
    )
    html = html.replace("<td>8.5 / 10</td>", "<td> </td>")
    assert parse_course_grades(html, "9001")[0] == GradeItem(
        "Quiz 1", "Quiz", "", "Fake Lecturer One"
    )


@pytest.mark.parametrize(
    ("value", "change"),
    [
        # Another course is selected than the one posted.
        ("9002", lambda html: html),
        # The GET answer: nothing chosen yet, no grade table.
        ("9001", lambda html: page(None)),
        ("9001", lambda html: html.replace("ContentPlaceHolder1_nttTr", "gradesRow")),
        ("9001", lambda html: html.replace("ContentPlaceHolder1_smCrsLst", "courses")),
        ("9001", lambda html: html.replace("<strong>Grade</strong>", "Mark")),
        (
            "9001",
            lambda html: html.replace(
                "<td><strong>Grade</strong></td>",
                "<td><strong>Grade</strong></td><td><strong>Grade</strong></td>",
            ),
        ),
        # A row lost a cell.
        ("9001", lambda html: html.replace("<td>Fake TA One</td>", "")),
        # A row without an element name.
        ("9001", lambda html: html.replace("<td>Quiz 1</td>", "<td></td>")),
        ("9001", lambda html: "<html><body><p>Something else</p></body></html>"),
    ],
)
def test_a_changed_page_is_a_layout_change(
    value: str, change: Callable[[str], str]
) -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_course_grades(change(page("9001")), value)
    assert raised.value.page == "portal course grades"
    assert "Fake" not in str(raised.value)


# Matching --------------------------------------------------------------------

LABELS = (
    "CSEN-401.Computer Programming Lab",
    "CSEN-402.Computer Organization",
    "MATH-401.Discrete Math",
    "DMET-501.Media Lab",
)


@pytest.mark.parametrize(
    ("query", "label"),
    [
        ("csen-401.computer programming lab", LABELS[0]),
        ("CSEN 401", LABELS[0]),
        ("csen401", LABELS[0]),
        ("discrete math", LABELS[2]),
        ("Organization", LABELS[1]),
        # The whole name wins over a partial match in another course.
        ("media lab", LABELS[3]),
        ("programming", LABELS[0]),
        ("math 401", LABELS[2]),
    ],
)
def test_a_course_is_matched_by_label_code_or_name(query: str, label: str) -> None:
    assert match_course_option(options(*LABELS), query).text == label


def test_several_matches_are_ambiguous_and_listed() -> None:
    with pytest.raises(Exception) as raised:
        match_course_option(options(*LABELS), "lab")
    message = str(raised.value)
    assert "**Error `ambiguous`:**" in message
    assert LABELS[0] in message and LABELS[3] in message
    assert LABELS[1] not in message


def test_no_match_lists_the_courses() -> None:
    with pytest.raises(Exception) as raised:
        match_course_option(options(*LABELS), "physics")
    message = str(raised.value)
    assert "**Error `not_found`:**" in message
    assert all(label in message for label in LABELS)
    assert "Choose a Course" not in message


def test_a_page_without_courses_is_not_found() -> None:
    with pytest.raises(Exception) as raised:
        match_course_option(options(), "csen 401")
    assert "**Error `not_found`:**" in str(raised.value)
    assert "get_midterm_results()" in str(raised.value)


# Tool ------------------------------------------------------------------------


@pytest.mark.parametrize("grade_access", [None, Access(), Access("someone-else")])
def test_with_grade_access_off_nothing_is_read(
    fake_portal: FakePortal, grade_access: Access | None
) -> None:
    fake_portal.serve_detail_pages()
    cache = MemoryCache()
    cache.put(DEV_USER_ID, course_grades_key("fake1"), {"course": "x"}, timedelta(1))

    result = call(
        server(fake_portal, grade_access=grade_access, cache=cache),
        "get_course_grades",
        course="fake1",
    )

    assert not result.is_error
    assert text(result) == GRADE_ACCESS_OFF
    assert fake_portal.requests == []


@pytest.mark.parametrize(
    "course", ["FAKE1", "fak-fake1", "introduction to fake", FAKE1.upper()]
)
def test_shows_the_chosen_courses_grades_with_one_postback(
    fake_portal: FakePortal, course: str
) -> None:
    fake_portal.serve_detail_pages()
    access = Access(DEV_USER_ID)

    result = call(
        server(fake_portal, grade_access=access), "get_course_grades", course=course
    )

    assert not result.is_error
    assert text(result) == FAKE1_TABLE
    assert access.checked == [DEV_USER_ID]
    assert fake_portal.methods() == [
        *(("GET", path) for path in BOOTSTRAP),
        GET_PAGE,
        POST_PAGE,
    ]
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(COURSE_GRADES_PATH, COURSE_TARGET, "9001")
    ]
    assert fake_portal.rejected_postbacks == []


def test_cells_are_escaped(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(
        FakeDetailData(
            grade_courses=[
                FakeGradeCourse(
                    "9001",
                    "FAK-FAKE1.Fake *Course*",
                    None,
                    [FakeGradeRow("Quiz", "Quiz | 1", "*9* / 10", "Fake_TA")],
                )
            ]
        )
    )

    output = text(
        call(server(fake_portal, grade_access=ON), "get_course_grades", course="fake1")
    )

    assert output.splitlines()[0] == r"## Grades: FAK-FAKE1.Fake \*Course\*"
    assert output.splitlines()[-3] == r"| Quiz | Quiz \| 1 | \*9\* / 10 | Fake_TA |"


def test_a_course_without_grades_says_so(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()

    result = call(
        server(fake_portal, grade_access=ON), "get_course_grades", course="make-believe"
    )

    assert not result.is_error
    assert text(result) == (
        f"## Grades: {FAKE2}\n\n{NO_COURSE_GRADES}\n\n{SEE_WEIGHTS.format('FAK-FAKE2')}"
    )


@pytest.mark.parametrize(
    ("course", "code"),
    [("fake", "ambiguous"), ("physics", "not_found")],
)
def test_an_unmatched_course_posts_nothing(
    fake_portal: FakePortal, course: str, code: str
) -> None:
    fake_portal.serve_detail_pages()
    cache = MemoryCache()

    result = call(
        server(fake_portal, grade_access=ON, cache=cache),
        "get_course_grades",
        course=course,
    )

    assert result.is_error
    assert f"**Error `{code}`:**" in text(result)
    assert FAKE1 in text(result) and FAKE2 in text(result)
    assert fake_portal.methods()[-1] == GET_PAGE
    assert fake_portal.accepted_postbacks == []
    assert cache.entries == {}


@pytest.mark.parametrize("course", ["", "   ", "--", "x" * 101])
def test_a_bad_course_argument_reads_nothing(
    fake_portal: FakePortal, course: str
) -> None:
    fake_portal.serve_detail_pages()

    result = call(
        server(fake_portal, grade_access=ON), "get_course_grades", course=course
    )

    assert result.is_error
    assert "**Error `not_found`:**" in text(result)
    assert fake_portal.requests == []


def test_grades_are_cached_for_thirty_minutes_and_refresh_reads_again(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    cache = MemoryCache()
    s = server(fake_portal, grade_access=ON, cache=cache)

    first = text(call(s, "get_course_grades", course="FAKE 1"))
    cache.advance(timedelta(minutes=29))
    second = text(call(s, "get_course_grades", course="fake-1"))
    assert fake_portal.methods().count(POST_PAGE) == 1
    assert second.startswith(first)
    assert "_Cached 29 min ago." in second

    cache.advance(timedelta(minutes=2))
    assert text(call(s, "get_course_grades", course="fake 1")) == first
    refreshed = text(call(s, "get_course_grades", course="fake 1", refresh=True))
    assert refreshed == first
    assert fake_portal.methods().count(POST_PAGE) == 3
    assert list(cache.entries) == [(DEV_USER_ID, "grades:course:fake 1")]


def test_a_cached_result_is_not_shown_once_access_is_off(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    access = Access(DEV_USER_ID)
    s = server(fake_portal, grade_access=access, cache=MemoryCache())
    call(s, "get_course_grades", course="fake1")

    access.users.clear()
    assert text(call(s, "get_course_grades", course="fake1")) == GRADE_ACCESS_OFF


def test_a_changed_page_is_layout_changed_and_not_cached(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    handle = fake_portal.handlers[COURSE_GRADES_PATH]

    def changed(request: object) -> Page:
        answer = handle(request)  # type: ignore[arg-type]
        assert isinstance(answer.body, str)
        body = answer.body.replace("ContentPlaceHolder1_nttTr", "gradesRow")
        return Page(answer.status, body, answer.headers)

    fake_portal.handlers[COURSE_GRADES_PATH] = changed
    cache = MemoryCache()

    result = call(
        server(fake_portal, grade_access=ON, cache=cache),
        "get_course_grades",
        course="fake1",
    )

    assert result.is_error
    assert text(result).startswith(
        "Error executing tool get_course_grades: **Error `layout_changed`:**"
    )
    assert "Fake Lecturer" not in text(result)
    assert cache.entries == {}


def test_a_closed_service_says_why(fake_portal: FakePortal) -> None:
    fake_portal.pages[COURSE_GRADES_PATH] = redirect_to(CLOSED)

    result = call(
        server(fake_portal, grade_access=ON), "get_course_grades", course="fake1"
    )

    assert result.is_error
    assert "**Error `service_closed`:**" in text(result)
    assert "Grades are not available now." in text(result)
    assert fake_portal.accepted_postbacks == []
