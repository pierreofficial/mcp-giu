"""`get_attendance_detail` (T098): the parser, the course matching, the output and
the tool on the fake portal's attendance page (T096 postback)."""

from collections.abc import Callable
from datetime import date, timedelta

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from fake_portal import (
    ATTENDANCE_DETAIL_PATH,
    ATTENDANCE_TARGET,
    AcceptedPostback,
    FakeAttendanceCourse,
    FakeDetailData,
    FakePortal,
    FakeSession,
)
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.attendance_detail import (
    AttendanceDetail,
    CourseOption,
    Session,
    course_option,
    parse_attendance_detail,
)
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools.attendance_detail import (
    ATTENDANCE_DETAIL_TTL,
    NO_PERCENTAGE,
    NO_SESSIONS,
    NO_WARNING,
    format_attendance_detail,
    match_courses,
)
from giu_cms_mcp.tools.attendance_warnings import FACULTY, UPDATE_NOTE

INTRO = "Winter 2026 - FAKE 101 - Introduction to Fake Studies"
APPLIED = "Winter 2026 - FAKE 202 - Applied Make-Believe"
COURSE = CourseOption(
    "900001", INTRO, "Winter 2026", "FAKE 101", "Introduction to Fake Studies"
)
SELECTED = ' selected="selected"'

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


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


def page_requests(fake_portal: FakePortal) -> list[str]:
    return [
        method
        for method, path in fake_portal.methods()
        if path == ATTENDANCE_DETAIL_PATH
    ]


def page(
    rows: str = (
        "<tr><td>1</td><td>Attended</td>"
        "<td>L01 - FAKE 101 - Introduction to Fake Studies L - 1FS T001 "
        "Tutorial @2026.10.05 - Regular - Slot1 - 1h</td></tr>"
    ),
    *,
    warnings: str = "",
    selected: str = "900001",
) -> str:
    options = "".join(
        f"<option{SELECTED if value == selected else ''} value='{value}'>{label}</option>"
        for value, label in (("0", "[Choose Course]"), ("900001", INTRO))
    )
    return (
        "<html><body><form>"
        "<table id='DG_AbsenceReport'><tr><td>SettingsTitle</td><td>Code</td>"
        f"<td>Name</td><td>AbsenceLevel</td></tr>{warnings}</table>"
        f"<select name='DDL_Courses' id='DDL_Courses'>{options}</select>"
        "<table id='DG_StudentCourseAttendance'>"
        "<tr><td>RowNumber</td><td>Attendance</td><td>SessionDsc</td></tr>"
        f"{rows}</table></form></body></html>"
    )


# Parser -----------------------------------------------------------------------


def test_course_options_split_into_season_code_and_name() -> None:
    assert course_option("900001", INTRO) == COURSE
    assert course_option("0", "[Choose Course]") is None
    assert course_option("7", "Some Odd Label") == CourseOption(
        "7", "Some Odd Label", "", "", "Some Odd Label"
    )


def test_each_row_is_a_session_with_its_date_and_type() -> None:
    rows = (
        "<tr><td>1</td><td>Attended</td><td>L01 - FAKE 101 - Intro L - 1FS T001 "
        "Tutorial @2026.10.05 - Regular - Slot1 - 1h</td></tr>"
        "<tr><td>2</td><td>Absent</td><td>L02 - FAKE 101 - Intro L - 1FS "
        "Lecture @2026.10.12 - Regular - Slot2 - 1h</td></tr>"
    )
    detail = parse_attendance_detail(page(rows), COURSE)
    assert detail.sessions == [
        Session(
            1,
            "Attended",
            "L01 - FAKE 101 - Intro L - 1FS T001 Tutorial @2026.10.05 - Regular - "
            "Slot1 - 1h",
            date(2026, 10, 5),
            "Tutorial",
        ),
        Session(
            2,
            "Absent",
            "L02 - FAKE 101 - Intro L - 1FS Lecture @2026.10.12 - Regular - Slot2 - 1h",
            date(2026, 10, 12),
            "Lecture",
        ),
    ]
    assert [s.absent for s in detail.sessions] == [False, True]
    assert detail.warning_level is None


def test_a_description_in_another_shape_keeps_no_date_or_type() -> None:
    rows = "<tr><td>1</td><td>Absent</td><td>Make-up session 2026-13-40</td></tr>"
    (session,) = parse_attendance_detail(page(rows), COURSE).sessions
    assert (session.day, session.kind, session.absent) == (None, None, True)
    assert session.description == "Make-up session 2026-13-40"


def test_a_header_only_table_is_no_sessions() -> None:
    assert parse_attendance_detail(page(""), COURSE).sessions == []


def test_the_course_warning_level_comes_from_the_same_page() -> None:
    warnings = (
        "<tr><td>Summer 2026 Settings</td><td>FAKE101</td><td>Old</td><td>3</td></tr>"
        "<tr><td>Winter 2026 Settings</td><td>FAKE 101</td><td>Intro</td><td>1</td></tr>"
        "<tr><td>Winter 2026 Settings</td><td>FAKE 202</td><td>Other</td><td>2</td></tr>"
    )
    detail = parse_attendance_detail(page(warnings=warnings), COURSE)
    assert detail.warning_level == 1


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            lambda h: h.replace("DG_StudentCourseAttendance", "DG_Other"),
            id="no table",
        ),
        pytest.param(lambda h: h.replace(">SessionDsc<", ">Session<"), id="column"),
        pytest.param(lambda h: h.replace("<td>Attended</td>", "<td></td>"), id="empty"),
        pytest.param(lambda h: h.replace("<td>1</td>", ""), id="cells"),
        pytest.param(lambda h: h.replace("DDL_Courses", "DDL_Other"), id="dropdown"),
        pytest.param(lambda h: h.replace("DG_AbsenceReport", "DG_X"), id="warnings"),
    ],
)
def test_a_changed_layout_raises(change: Callable[[str], str]) -> None:
    with pytest.raises(LayoutChanged):
        parse_attendance_detail(change(page()), COURSE)


def test_a_page_showing_another_course_raises() -> None:
    with pytest.raises(LayoutChanged):
        parse_attendance_detail(page(selected="0"), COURSE)


# Matching ---------------------------------------------------------------------

COURSES = [
    COURSE,
    CourseOption("900002", APPLIED, "Winter 2026", "FAKE 202", "Applied Make-Believe"),
    CourseOption(
        "900003",
        "Winter 2026 - FAKE 2020 - Applied Fake Studies",
        "Winter 2026",
        "FAKE 2020",
        "Applied Fake Studies",
    ),
]


@pytest.mark.parametrize(
    ("query", "values"),
    [
        (INTRO.upper(), ["900001"]),
        ("fake202", ["900002"]),
        ("applied make-believe", ["900002"]),
        ("intro", ["900001"]),
        ("applied", ["900002", "900003"]),
        ("fake studies", ["900001", "900003"]),
        ("calculus", []),
        ("--", []),
    ],
)
def test_course_matching(query: str, values: list[str]) -> None:
    assert [c.value for c in match_courses(query, COURSES)] == values


# Output -----------------------------------------------------------------------


def session(number: int, attendance: str, kind: str | None) -> Session:
    day = date(2026, 10, number) if kind else None
    return Session(number, attendance, f"Session {number}", day, kind)


def test_the_output_counts_absences_by_type_without_a_percentage() -> None:
    detail = AttendanceDetail(
        COURSE,
        [
            session(1, "Attended", "Lecture"),
            session(2, "Absent", "Tutorial"),
            session(3, "Absent", "Lecture"),
        ],
        2,
    )
    output = format_attendance_detail(detail)
    assert output == (
        "## Attendance \N{EN DASH} FAKE 101 Introduction to Fake Studies "
        "(Winter 2026)\n\n"
        "Absent from 2 of 3 recorded sessions.\n\n"
        f"**Attendance warning:** level 2, Second warning. {FACULTY}\n\n"
        "| Session type | Recorded | Absent |\n|---|---|---|\n"
        "| Lecture | 2 | 1 |\n| Tutorial | 1 | 1 |\n| **Total** | 3 | 2 |\n\n"
        "| # | Date | Type | Attendance |\n|---|---|---|---|\n"
        "| 1 | 2026-10-01 | Lecture | Attended |\n"
        "| 2 | 2026-10-02 | Tutorial | **Absent** |\n"
        "| 3 | 2026-10-03 | Lecture | **Absent** |\n\n"
        f"{NO_PERCENTAGE}\n\n{UPDATE_NOTE}"
    )
    assert "%" not in output.replace(NO_PERCENTAGE, "")


def test_an_unparsed_description_is_shown() -> None:
    detail = AttendanceDetail(COURSE, [session(1, "Absent", None)], None)
    output = format_attendance_detail(detail)
    assert "| Other | 1 | 1 |" in output
    assert "**Total**" not in output
    assert "| # | Date | Type | Attendance | Session |" in output
    assert "| 1 |  |  | **Absent** | Session 1 |" in output
    assert NO_WARNING in output


def test_no_sessions_says_so() -> None:
    output = format_attendance_detail(AttendanceDetail(COURSE, [], None))
    assert NO_SESSIONS in output
    assert NO_PERCENTAGE not in output


# Tool -------------------------------------------------------------------------


def test_the_tool_chooses_the_course_with_one_allowed_postback(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    fake_portal.serve_detail_pages()
    result = call(server(fake_cms, fake_portal), "get_attendance_detail", course="101")
    assert not result.is_error, text(result)
    output = text(result)
    assert "## Attendance \N{EN DASH} FAKE 101" in output
    assert "Absent from 1 of 2 recorded sessions." in output
    assert "| Practical | 2 | 1 |" in output
    assert "| 2 | 2026-10-12 | Practical | **Absent** |" in output
    assert NO_WARNING in output
    assert page_requests(fake_portal) == ["GET", "POST"]
    assert fake_portal.accepted_postbacks == [
        AcceptedPostback(ATTENDANCE_DETAIL_PATH, ATTENDANCE_TARGET, "900001")
    ]
    assert fake_portal.rejected_postbacks == []


def test_a_course_with_no_sessions(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()
    result = call(
        server(fake_cms, fake_portal), "get_attendance_detail", course="FAKE 202"
    )
    assert NO_SESSIONS in text(result)


def test_the_warning_level_is_shown(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(
        FakeDetailData(
            attendance_warnings=[
                ("Winter 2026 Fake Settings", "FAKE 101", "Intro", 3),
            ]
        )
    )
    output = text(
        call(server(fake_cms, fake_portal), "get_attendance_detail", course="fake101")
    )
    assert "level 3, Dropped from the course" in output


@pytest.mark.parametrize(
    ("course", "code", "listed"),
    [
        ("calculus", "not_found", [INTRO, APPLIED]),
        ("fake", "ambiguous", [INTRO, APPLIED]),
    ],
)
def test_no_match_or_several_post_nothing(
    fake_cms: FakeCms,
    fake_portal: FakePortal,
    course: str,
    code: str,
    listed: list[str],
) -> None:
    fake_portal.serve_detail_pages()
    result = call(server(fake_cms, fake_portal), "get_attendance_detail", course=course)
    assert result.is_error
    output = text(result)
    assert f"`{code}`" in output
    for label in listed:
        assert label in output
    assert page_requests(fake_portal) == ["GET"]
    assert fake_portal.accepted_postbacks == []


def test_a_portal_with_no_courses(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(FakeDetailData(attendance_courses=[]))
    result = call(server(fake_cms, fake_portal), "get_attendance_detail", course="x")
    assert "`not_found`" in text(result)
    assert "lists no courses" in text(result)


def test_an_empty_course_reads_nothing(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    fake_portal.serve_detail_pages()
    result = call(server(fake_cms, fake_portal), "get_attendance_detail", course=" - ")
    assert "`not_found`" in text(result)
    assert page_requests(fake_portal) == []


def test_a_changed_layout_is_a_layout_changed_error(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    data = fake_portal.serve_detail_pages()
    data.attendance_courses[0].sessions.append(FakeSession("", "Session"))
    result = call(server(fake_cms, fake_portal), "get_attendance_detail", course="101")
    assert result.is_error
    assert "layout_changed" in text(result)


def test_the_result_is_cached_per_course_and_refresh_reads_again(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    data = fake_portal.serve_detail_pages()
    call(tools, "get_attendance_detail", course="FAKE 101")

    data.attendance_courses[0] = FakeAttendanceCourse("900001", INTRO, [])
    cache.advance(timedelta(minutes=12))
    cached = text(call(tools, "get_attendance_detail", course="fake  101"))
    assert "Absent from 1 of 2" in cached
    assert cached.endswith("_Cached 12 min ago. Use refresh: true for a fresh copy._")
    assert page_requests(fake_portal) == ["GET", "POST"]

    call(tools, "get_attendance_detail", course="FAKE 202")
    assert len(page_requests(fake_portal)) == 4

    fresh = text(call(tools, "get_attendance_detail", course="FAKE 101", refresh=True))
    assert NO_SESSIONS in fresh
    assert "Cached" not in fresh
    assert len(page_requests(fake_portal)) == 6


def test_the_cache_expires_after_its_ttl(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    fake_portal.serve_detail_pages()
    call(tools, "get_attendance_detail", course="101")
    cache.advance(ATTENDANCE_DETAIL_TTL)
    call(tools, "get_attendance_detail", course="101")
    assert len(page_requests(fake_portal)) == 4


def test_errors_are_not_cached(fake_cms: FakeCms, fake_portal: FakePortal) -> None:
    cache = MemoryCache()
    tools = server(fake_cms, fake_portal, cache)
    data = fake_portal.serve_detail_pages(FakeDetailData(attendance_courses=[]))
    assert call(tools, "get_attendance_detail", course="101").is_error
    assert cache.entries == {}
    data.attendance_courses.append(FakeAttendanceCourse("900001", INTRO, []))
    assert not call(tools, "get_attendance_detail", course="101").is_error
