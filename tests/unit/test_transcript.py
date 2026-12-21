"""The transcript page parser and `get_transcript` (T099): the fake portal's
PLACEHOLDER result layout (see `parsers.transcript`), grade access in memory."""

from datetime import timedelta
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_portal import (
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    STUDY_YEAR_TARGET,
    TRANSCRIPT_PATH,
    AcceptedPostback,
    FakeDetailData,
    FakePortal,
    FakeStudyYear,
)
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import DEV_USER_ID, create_dev_server
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.portal_evaluations import COURSE_PATH, STAFF_PATH
from giu_cms_mcp.parsers.transcript import (
    Gpa,
    TranscriptCourse,
    TranscriptPage,
    find_year,
    latest_year,
    normalize_year,
    parse_transcript,
    study_years,
)
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.forms import Option
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.grade_access import GRADES_KEY_PREFIX, GRADES_TTL
from giu_cms_mcp.tools.grades import GRADE_ACCESS_OFF
from giu_cms_mcp.tools.transcript import (
    NO_COURSES,
    NO_GPA,
    NO_STUDY_YEARS,
    TRANSCRIPT_KEY_PREFIX,
    TRANSCRIPT_LOCKED,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

EVALUATIONS = Path(__file__).parent.parent / "fixtures" / "portal" / "evaluations"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]
YEARS = [
    FakeStudyYear(
        "11", "2024-2025", [("FAKE 101 Fake Course One", "A", "6")], gpa="1.3"
    ),
    FakeStudyYear(
        "12",
        "2025-2026",
        [("FAKE 202 Fake Course Two", "B+", "4"), ("FAKE 303 Fake | Pipes", "", "2")],
        gpa="1.7",
    ),
]
OPTIONS = [
    Option("", "Choose Study Year"),
    Option("11", "2024-2025"),
    Option("12", "2025-2026"),
]
CACHED_5_MIN = "_Cached 5 min ago. Use refresh: true for a fresh copy._"


class Access:
    """Grade access in memory: the users who turned it on; records each check."""

    def __init__(self, *users: str) -> None:
        self.users = set(users)
        self.checked: list[str] = []

    def has_grade_access(self, user_id: str) -> bool:
        self.checked.append(user_id)
        return user_id in self.users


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
        cache=cache or MemoryCache(),
        grade_access=grade_access or Access(DEV_USER_ID),
    )


def serve(portal: FakePortal, *, locked: bool = False) -> None:
    portal.serve_detail_pages(
        FakeDetailData(study_years=list(YEARS), transcript_locked=locked)
    )


def transcript(portal: FakePortal, **arguments: object) -> str:
    result = call(server(portal), "get_transcript", **arguments)
    assert not result.is_error, text(result)
    return text(result)


def page(
    *,
    selected: str = "12",
    table: str = (
        "<table id='ContentPlaceHolder1_transcriptGrid'>"
        "<tr><th>Course</th><th>Grade</th><th>Credit Hours</th></tr>"
        "<tr><td>FAKE 202 Fake Course Two</td><td>B+</td><td>4</td></tr>"
        "<tr><td>FAKE 303 Fake Course Three</td><td></td><td></td></tr>"
        "</table>"
    ),
    labels: str = "<span id='ContentPlaceHolder1_gpaLbl'>Cumulative GPA: 1.7</span>",
) -> str:
    options = "".join(
        f"<option value='{o.value}'{' selected' if o.value == selected else ''}>"
        f"{o.text}</option>"
        for o in OPTIONS
    )
    return (
        "<html><body><form>"
        f"<select name='{STUDY_YEAR_TARGET}' id='ContentPlaceHolder1_stdYrLst'>"
        f"{options}</select>{labels}{table}</form></body></html>"
    )


# Parser ----------------------------------------------------------------------


def test_parses_the_courses_and_the_gpa() -> None:
    assert parse_transcript(page(), year_value="12") == TranscriptPage(
        courses=(
            TranscriptCourse("FAKE 202 Fake Course Two", "B+", "4"),
            TranscriptCourse("FAKE 303 Fake Course Three", "", ""),
        ),
        gpas=(Gpa("Cumulative GPA", "1.7"),),
    )


def test_a_header_only_table_without_a_gpa_is_an_empty_year() -> None:
    html = page(
        table="<table id='ContentPlaceHolder1_transcriptGrid'>"
        "<tr><td>Grade</td><td>Course</td><td>Credit Hours</td></tr></table>",
        labels="<span id='ContentPlaceHolder1_msgLbl'></span>",
    )
    assert parse_transcript(html, year_value="12") == TranscriptPage((), ())


def test_reads_every_gpa_the_page_shows() -> None:
    labels = (
        "<span id='ContentPlaceHolder1_a'>Semester GPA: 2.0</span>"
        "<label id='ContentPlaceHolder1_b'>Cumulative GPA 1.85</label>"
        "<span id='other'>GPA: 4.0</span>"
    )
    assert parse_transcript(page(labels=labels), year_value="12").gpas == (
        Gpa("Semester GPA", "2.0"),
        Gpa("Cumulative GPA", "1.85"),
    )


@pytest.mark.parametrize(
    "html",
    [
        page(selected="11"),
        page(selected="none"),
        page(table=""),
        page().replace("transcriptGrid", "resultGrid"),
        page().replace("<th>Grade</th>", "<th>Mark</th>"),
        page().replace("<th>Credit Hours</th>", "<th>Grade</th>"),
        page().replace("<td>4</td>", "<td>four</td>"),
        page().replace("<td>4</td>", "<td>\N{ARABIC-INDIC DIGIT FOUR}</td>"),
        page().replace("<td>4</td>", ""),
        page().replace("<td>FAKE 202 Fake Course Two</td>", "<td> </td>"),
        page(labels="<span id='ContentPlaceHolder1_gpaLbl'>GPA: n/a</span>"),
        page(table="<table id='ContentPlaceHolder1_transcriptGrid'></table>"),
    ],
    ids=[
        "other-year-selected",
        "no-year-selected",
        "no-table",
        "renamed-table",
        "renamed-header",
        "duplicate-header",
        "word-credit-hours",
        "non-ascii-credit-hours",
        "short-row",
        "no-course-name",
        "gpa-without-number",
        "no-rows",
    ],
)
def test_a_changed_page_is_layout_changed(html: str) -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_transcript(html, year_value="12")
    assert raised.value.page == "portal transcript"


def test_study_years_skip_the_placeholder_and_pick_the_latest() -> None:
    shuffled = [OPTIONS[0], OPTIONS[2], OPTIONS[1]]
    assert study_years(shuffled) == [OPTIONS[2], OPTIONS[1]]
    assert latest_year(shuffled) == OPTIONS[2]
    assert latest_year(OPTIONS[:1]) is None


@pytest.mark.parametrize(
    "year", ["2024-2025", "2024/2025", "2024-25", " 2024 / 25 ", "2024\N{EN DASH}2025"]
)
def test_finds_a_year_written_several_ways(year: str) -> None:
    assert normalize_year(year) == "2024-2025"
    assert find_year(OPTIONS, year) == OPTIONS[1]


def test_an_unknown_year_is_not_found() -> None:
    assert find_year(OPTIONS, "2019-2020") is None
    assert find_year(OPTIONS, "last year") is None


@pytest.mark.parametrize("label", ["Year 2024", "2024-2026", "2024-25"])
def test_an_unexpected_year_label_is_layout_changed(label: str) -> None:
    with pytest.raises(LayoutChanged):
        study_years([*OPTIONS, Option("13", label)])


# Tool ------------------------------------------------------------------------


def test_shows_the_latest_year_with_its_gpa_and_the_other_years(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal)

    reply = transcript(fake_portal)

    assert reply.startswith("## Transcript 2025-2026")
    assert "| Course | Grade | Credit hours |" in reply
    assert "| FAKE 202 Fake Course Two | B+ | 4 |" in reply
    assert "| FAKE 303 Fake \\| Pipes | not published yet | 2 |" in reply
    assert "- Cumulative GPA: 1.7" in reply
    assert "Other study years: 2024-2025." in reply
    assert '`get_transcript(year="2024-2025")`' in reply
    assert fake_portal.methods() == [
        *(("GET", path) for path in BOOTSTRAP),
        ("GET", TRANSCRIPT_PATH),
        ("POST", TRANSCRIPT_PATH),
    ]
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(TRANSCRIPT_PATH, STUDY_YEAR_TARGET, "12")
    ]
    assert fake_portal.rejected_postbacks == []


def test_year_picks_another_study_year(fake_portal: FakePortal) -> None:
    serve(fake_portal)

    reply = transcript(fake_portal, year="2024/25")

    assert reply.startswith("## Transcript 2024-2025")
    assert "| FAKE 101 Fake Course One | A | 6 |" in reply
    assert "FAKE 202" not in reply
    assert "- Cumulative GPA: 1.3" in reply
    assert "Other study years: 2025-2026." in reply
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(TRANSCRIPT_PATH, STUDY_YEAR_TARGET, "11")
    ]


def test_an_unknown_year_lists_the_years_and_posts_nothing(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal)

    result = call(server(fake_portal), "get_transcript", year="2019-2020")

    assert result.is_error
    assert "not_found" in text(result)
    assert "no study year 2019-2020" in text(result)
    assert "2024-2025, 2025-2026" in text(result)
    assert ("POST", TRANSCRIPT_PATH) not in fake_portal.methods()


def test_no_study_years_is_a_result(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(
        FakeDetailData(study_years=[], transcript_locked=False)
    )

    assert transcript(fake_portal) == f"## Transcript\n\n{NO_STUDY_YEARS}"
    assert ("POST", TRANSCRIPT_PATH) not in fake_portal.methods()


def test_a_year_without_courses_or_gpa(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(
        FakeDetailData(
            study_years=[FakeStudyYear("12", "2025-2026")], transcript_locked=False
        )
    )

    assert transcript(fake_portal) == (
        f"## Transcript 2025-2026\n\n{NO_COURSES}\n\n{NO_GPA}"
    )


def test_locked_lists_the_pending_evaluations_and_posts_nothing(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, locked=True)
    fake_portal.pages[STAFF_PATH] = Page(
        body=(EVALUATIONS / "staff_pending.html").read_text(encoding="utf-8")
    )
    fake_portal.pages[COURSE_PATH] = Page(
        body=(EVALUATIONS / "course_pending.html").read_text(encoding="utf-8")
    )
    cache = MemoryCache()

    reply = call(server(fake_portal, cache=cache), "get_transcript")

    assert not reply.is_error, text(reply)
    assert text(reply).startswith(f"## Transcript\n\n{TRANSCRIPT_LOCKED}")
    assert "## Pending evaluations" in text(reply)
    assert "| Dr. Example Lecturer |" in text(reply)
    assert all(method == "GET" for method, _ in fake_portal.methods())
    assert fake_portal.paths() == [*BOOTSTRAP, TRANSCRIPT_PATH, STAFF_PATH, COURSE_PATH]
    # Only the pending evaluations are cached (by their own tool's key).
    assert [key for _, key in cache.entries] == ["portal:evaluations"]


def test_locked_with_unreadable_evaluations_points_to_the_tool(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, locked=True)
    fake_portal.pages[STAFF_PATH] = Page(body="<html><body>new page</body></html>")

    reply = transcript(fake_portal)

    assert reply.startswith(f"## Transcript\n\n{TRANSCRIPT_LOCKED}")
    assert "`get_pending_evaluations()`" in reply


def test_grade_access_off_reads_nothing(fake_portal: FakePortal) -> None:
    serve(fake_portal)
    access = Access()
    cache = MemoryCache()

    result = call(
        server(fake_portal, grade_access=access, cache=cache), "get_transcript"
    )

    assert text(result) == GRADE_ACCESS_OFF
    assert access.checked == [DEV_USER_ID]
    assert fake_portal.requests == []


def test_cached_per_year_for_the_grades_ttl_and_refresh_reads_again(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal)
    cache = MemoryCache()
    app = server(fake_portal, cache=cache)

    assert not call(app, "get_transcript").is_error
    cache.advance(timedelta(minutes=5))
    cached = text(call(app, "get_transcript"))
    assert cached.endswith(CACHED_5_MIN)
    assert len(fake_portal.accepted_postbacks) == 1

    assert not call(app, "get_transcript", year="2024-2025").is_error
    assert len(fake_portal.accepted_postbacks) == 2

    assert not text(call(app, "get_transcript", refresh=True)).endswith(CACHED_5_MIN)
    assert len(fake_portal.accepted_postbacks) == 3

    cache.advance(GRADES_TTL)
    assert not call(app, "get_transcript").is_error
    assert len(fake_portal.accepted_postbacks) == 4

    assert set(cache.entries) == {
        (DEV_USER_ID, f"{TRANSCRIPT_KEY_PREFIX}latest"),
        (DEV_USER_ID, f"{TRANSCRIPT_KEY_PREFIX}2024-2025"),
    }
    # Under `grades:`, so turning grade access off deletes them (T093).
    assert TRANSCRIPT_KEY_PREFIX.startswith(GRADES_KEY_PREFIX)


def test_a_cached_transcript_is_not_shown_once_access_is_off(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal)
    access = Access(DEV_USER_ID)
    app = server(fake_portal, grade_access=access)
    assert not call(app, "get_transcript").is_error

    access.users.clear()
    assert text(call(app, "get_transcript")) == GRADE_ACCESS_OFF
    assert len(fake_portal.accepted_postbacks) == 1


def test_a_changed_result_page_is_layout_changed_and_not_cached(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(
        FakeDetailData(
            study_years=[FakeStudyYear("12", "2025-2026", [("FAKE 1", "A", "x")])],
            transcript_locked=False,
        )
    )
    cache = MemoryCache()

    result = call(server(fake_portal, cache=cache), "get_transcript")

    assert result.is_error
    assert "layout_changed" in text(result)
    assert cache.entries == {}
