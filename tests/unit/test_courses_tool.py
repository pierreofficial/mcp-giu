import asyncio
import logging
import re
from datetime import date
from typing import Any

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms, Page
from mcp.client import Client
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult
from tool_harness import CMS, HTML, call, dev_server, fixture, page_requests, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH, Season
from giu_cms_mcp.parsers.course_page import (
    COURSE_PAGE_PATH,
    ContentItem,
    CoursePage,
    Week,
    course_page_path,
)
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.server import create_server
from giu_cms_mcp.tools.course_arg import ResolvedCourse
from giu_cms_mcp.tools.courses import format_course, format_courses

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def test_lists_the_current_courses(fake_cms: FakeCms) -> None:
    """The season marked current on the all-courses page, with one request."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )

    result = call(dev_server(fake_cms))

    assert not result.is_error
    assert text(result) == (
        "## Current courses (seasonId: 70)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 401 | Example Programming Lab | 2617 | 70 | yes |\n"
        "| MATH 000 | Example Mathematics | 2618 | 70 | yes |"
    )
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"]


def test_both_pages_give_the_same_current_courses(fake_cms: FakeCms) -> None:
    """The reply doesn't show which page it came from (T159)."""
    page = fixture("normal", page="all_courses")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=page, headers=HTML)
    # The home page fixture without its third course, which the other page lacks.
    home = re.sub(
        r"<tr>(?:(?!</tr>).)*2619.*?</tr>", "", fixture("normal"), flags=re.DOTALL
    )
    fake_cms.pages[HOME_PATH] = Page(body=home, headers=HTML)

    marked = call(dev_server(fake_cms))
    unmarked = page.replace("Current Season", "")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=unmarked, headers=HTML)
    from_home = call(dev_server(fake_cms))

    assert not marked.is_error
    assert text(marked) == text(from_home)
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{HOME_PATH}",
    ]


def test_season_current_is_the_default(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    server = dev_server(fake_cms)

    default = call(server)
    current = call(server, season=" Current ")

    assert not current.is_error
    assert text(current) == text(default)


def test_season_all_lists_every_season_newest_first(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )

    result = call(dev_server(fake_cms), season="all")

    assert not result.is_error
    assert text(result) == (
        "## All courses (3 seasons, 5 courses)\n"
        "\n"
        "### Winter 2026 (`seasonId: 70`, current)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 401 | Example Programming Lab | 2617 | 70 | yes |\n"
        "| MATH 000 | Example Mathematics | 2618 | 70 | yes |\n"
        "\n"
        "### Spring 2026 (`seasonId: 65`)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 301 | Example Data Structures | 2501 | 65 | yes |\n"
        "| PHYS 000 | Example Physics | 2502 | 65 | no (Canceled) |\n"
        "\n"
        "### Winter 2025 (`seasonId: 60`)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 101 | Example Introduction | 2401 | 60 | yes |"
    )
    pages = [r.url for r in fake_cms.requests if r.ntlm_message_type is None]
    assert pages == [f"https://cms.giu-uni.de{ALL_COURSES_PATH}"]


def test_season_all_edge_cases(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("edge", page="all_courses"), headers=HTML
    )

    result = text(call(dev_server(fake_cms), season="all"))

    assert result.splitlines()[0] == "## All courses (3 seasons, 3 courses)"
    assert "### Summer 2026 (`seasonId: 69`)" in result
    assert "### season (`seasonId: 58`)\n\nNo courses in this season." in result
    assert "current" not in result


def test_season_all_without_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("empty", page="all_courses"), headers=HTML
    )

    result = call(dev_server(fake_cms), season="all")

    assert not result.is_error
    assert text(result) == "## All courses\n\nNo courses in any season."


@pytest.mark.parametrize("season", [65, "65"])
def test_season_id_lists_that_season_only(fake_cms: FakeCms, season: Any) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )

    result = call(dev_server(fake_cms), season=season)

    assert not result.is_error
    assert text(result) == (
        "## Courses in Spring 2026 (`seasonId: 65`)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 301 | Example Data Structures | 2501 | 65 | yes |\n"
        "| PHYS 000 | Example Physics | 2502 | 65 | no (Canceled) |"
    )


def test_unknown_season_id_is_not_found(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )

    result = call(dev_server(fake_cms), season=99)

    assert result.is_error
    assert text(result).endswith(
        "**Error `not_found`:** You have no courses in season 99. Call "
        '`list_courses(season="all")` to see every season with its seasonId.'
    )


@pytest.mark.parametrize("season", ["last", "-70", "7.5", "٧٠", 0, -3, ""])
def test_invalid_season_is_not_found_without_a_request(
    fake_cms: FakeCms, season: Any
) -> None:
    result = call(dev_server(fake_cms), season=season)

    assert result.is_error
    assert "**Error `not_found`:** season must be" in text(result)
    assert 'list_courses(season="all")' in text(result)
    assert not [r for r in fake_cms.requests if r.ntlm_message_type is None]


def test_no_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("empty", page="all_courses"), headers=HTML
    )
    fake_cms.pages[HOME_PATH] = Page(body=fixture("empty"), headers=HTML)

    result = call(dev_server(fake_cms))

    assert not result.is_error
    assert text(result) == "## Current courses\n\nNo courses in the current season."


def test_dropped_course_and_pipes_in_names() -> None:
    courses = [
        Course("DMET000", "Example Media (Lab | Tutorial)", 3001, 71, "Active"),
        Course("CSEN 000", "Example Course", 3003, 71, "Canceled"),
    ]

    assert format_courses(courses).splitlines()[4:] == [
        "| DMET000 | Example Media (Lab \\| Tutorial) | 3001 | 71 | yes |",
        "| CSEN 000 | Example Course | 3003 | 71 | no (Canceled) |",
    ]


@pytest.mark.parametrize(
    ("page", "code"),
    [
        (Page(body=fixture("layout_changed"), headers=HTML), "layout_changed"),
        (
            Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            "not_found",
        ),
        (Page(status=503, body="Service Unavailable"), "cms_unavailable"),
    ],
)
def test_home_page_failures_are_tool_errors_with_a_code(
    fake_cms: FakeCms, page: Page, code: str
) -> None:
    # No season is marked current, so the home page is read.
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("edge", page="all_courses"), headers=HTML
    )
    fake_cms.pages[HOME_PATH] = page

    result = call(dev_server(fake_cms))

    assert result.is_error
    assert f"**Error `{code}`:**" in text(result)
    assert "<" not in text(result)


@pytest.mark.parametrize(
    ("page", "message"),
    [
        (
            Page(body=fixture("layout_changed", page="all_courses"), headers=HTML),
            "**Error `layout_changed`:**",
        ),
        (
            Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            "**Error `not_found`:** The CMS page with all your courses was not found.",
        ),
        (Page(status=503, body="Service Unavailable"), "**Error `cms_unavailable`:**"),
    ],
)
@pytest.mark.parametrize("season", [70, "current"])
def test_all_courses_failures_are_tool_errors(
    fake_cms: FakeCms, page: Page, message: str, season: Any
) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = page

    result = call(dev_server(fake_cms), season=season)

    assert result.is_error
    assert message in text(result)
    assert "<" not in text(result)
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"]


def test_wrong_password_is_one_401_and_a_clear_message(fake_cms: FakeCms) -> None:
    wrong_password = "Wrong-Passw0rd!"

    server = dev_server(fake_cms, wrong_password)
    sent: list[int] = []

    async def run() -> list[CallToolResult]:
        results = []
        async with Client(server) as client:
            for _ in range(2):
                results.append(await client.call_tool("list_courses", {}))
                sent.append(len(fake_cms.requests))
        return results

    first, second = asyncio.run(run())

    # One login attempt; the second call sends nothing.
    assert len(fake_cms.authenticate_messages()) == 1
    assert sent[0] == sent[1]
    for result in (first, second):
        assert result.is_error
        message = text(result)
        assert "**Error `auth_invalid`:**" in message
        assert "username or password" in message
        assert FAKE_USERNAME not in message
        assert wrong_password not in message


class TwoAccounts:
    """Two students, each with an account on their own fake CMS."""

    def __init__(self) -> None:
        self.accounts = {
            "user-a": (FAKE_USERNAME, FAKE_PASSWORD),
            "user-b": ("other.student", "Other-Passw0rd!"),
        }

    async def credentials(self, user_id: str) -> CmsCredentials:
        username, password = self.accounts[user_id]
        return CmsCredentials(Secret(username), nt_hash_from_password(Secret(password)))

    async def mark_invalid(self, user_id: str) -> None:
        pass


def test_each_user_sees_only_their_own_courses(fake_cms: FakeCms) -> None:
    other_hash = nt_hash_from_password(Secret("Other-Passw0rd!")).get_secret_value()
    other_cms = FakeCms(bytes.fromhex(other_hash), username="other.student")
    page = fixture("normal", page="all_courses")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=page, headers=HTML)
    other_page = page.replace("2617", "3001")
    other_cms.pages[ALL_COURSES_PATH] = Page(body=other_page, headers=HTML)
    transports = {FAKE_USERNAME: fake_cms, "other.student": other_cms}
    caller: list[str] = []

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            transport = transports[credentials.username.get_secret_value()]
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=transport
            )

        return SessionPool(source, client_factory=client)

    def resolve_user_id(_: Context[Any, Any]) -> str:
        return caller[-1]

    server = create_server(TwoAccounts(), resolve_user_id, pool_factory=pool_factory)

    async def run() -> list[str]:
        results = []
        async with Client(server) as client:
            for user_id in ("user-a", "user-b", "user-a"):
                caller.append(user_id)
                results.append(text(await client.call_tool("list_courses", {})))
        return results

    a_first, b, a_again = asyncio.run(run())

    assert "2617" in a_first and "3001" not in a_first
    assert "3001" in b and "2617" not in b
    assert a_again == a_first
    assert len(fake_cms.authenticate_messages()) == 1
    assert len(other_cms.authenticate_messages()) == 1


# get_course ------------------------------------------------------------------


def serve_course(fake_cms: FakeCms, page: str, **ids: int) -> None:
    """Serve the all-courses fixture and a course page (at any courseId and seasonId)."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    body = fixture(page, page="course_page")
    if "courseid" in ids:
        old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
        assert old is not None
        body = body.replace(f"({old[1]})", f"({ids['courseid']})")
    for name, value in ids.items():
        body = re.sub(rf'(HiddenField{name}" value=")[0-9]+"', rf'\g<1>{value}"', body)
    fake_cms.pages[COURSE_PAGE_PATH] = Page(body=body, headers=HTML)


def test_get_course_returns_announcements_then_weeks_and_items(
    fake_cms: FakeCms,
) -> None:
    serve_course(fake_cms, "normal")

    result = call(dev_server(fake_cms), "get_course", course="CSEN 401", season=70)

    assert not result.is_error
    assert text(result) == (
        "## CSEN 401 – Example Programming Lab (`courseId: 2617`) in "
        "Winter 2026 (`seasonId: 70`, current)\n"
        "\n"
        "### Announcements\n"
        "\n"
        "**Welcome** to the example course.\n"
        "\n"
        "Quiz 1 is on *Sunday*. See the [syllabus](https://example.com/syllabus).\n"
        "\n"
        "| TA | Office hours |\n"
        "|---|---|\n"
        "| Dr. Example | Monday 10:00 |\n"
        "\n"
        "### Week 2026-11-30\n"
        "\n"
        "**Announcement:** Lab 5 moved to Tuesday.\n"
        "\n"
        "**Description:** Week 9 - Example topics\n"
        "\n"
        "- **1. Lecture 9 slides** (Lecture slides, PDF "
        "`GIU_2617_70_9001_20261130120000.pdf`) — `contentId: 5001`\n"
        "- **2. Project spec** (Project, ZIP "
        "`GIU_2617_70_9001_20261130123000.zip`) — `contentId: 5002`\n"
        "  - Fake description of the project milestone.\n"
        "- **3. Lecture 9 recording** (VoD, MP4 "
        "`GIU_2617_70_9001_20261130140000.mp4`) — `contentId: 5003`\n"
        "  - Video (link only): <https://cms.giu-uni.de/Uploads/70/2617/9001/"
        "GIU_2617_70_9001_20261130140000.mp4>\n"
        "- **4. Project submission** (Other) — `contentId: 5004`\n"
        "  - Submit with the form and push to the repository.\n"
        "  - Link: <https://forms.example.com/submit>\n"
        "  - Link: <https://github.com/example/project>\n"
        "\n"
        "### Week 2026-11-23\n"
        "\n"
        "**Description:** Week 8 - More example topics\n"
        "\n"
        "- **1. Tutorial 8** (Tutorial notes, PPTX "
        "`GIU_2617_70_9000_20261123090000.pptx`) — `contentId: 4990`"
    )
    # The video is a link only: nothing under /Uploads/ is fetched.
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{course_page_path(2617, 70)}",
    ]


@pytest.mark.parametrize(
    ("arguments", "note"),
    [
        (
            {"course": "CSEN 301"},
            (
                "_No season given: showing Spring 2026 (`seasonId: 65`), the latest "
                "season with this course._"
            ),
        ),
        ({"course": 2501, "season": 65}, None),
        ({"course": "data structures", "season": "65"}, None),
    ],
)
def test_get_course_opens_a_previous_season_course(
    fake_cms: FakeCms, arguments: dict[str, Any], note: str | None
) -> None:
    serve_course(fake_cms, "edge", courseid=2501, seasonid=65)

    result = call(dev_server(fake_cms), "get_course", **arguments)

    assert not result.is_error
    blocks = text(result).split("\n\n")
    assert blocks[0] == (
        "## CSEN 301 – Example Data Structures (`courseId: 2501`) in "
        "Spring 2026 (`seasonId: 65`)"
    )
    if note is None:
        assert blocks[1] == "### Announcements"
    else:
        assert blocks[1:3] == [note, "### Announcements"]
    assert "- **13. ملخص الدرس** (Supplementary notes) — `contentId: 7102`" in text(
        result
    )
    assert "### Week 2025-02-23\n\n_No items._" in text(result)
    assert page_requests(fake_cms)[-1] == f"{CMS}{course_page_path(2501, 65)}"


def test_get_course_page_not_found(fake_cms: FakeCms) -> None:
    serve_course(fake_cms, "normal")
    fake_cms.pages[COURSE_PAGE_PATH] = Page(
        body=fixture("does_not_exist", page="error_page"), headers=HTML
    )

    result = call(dev_server(fake_cms), "get_course", course=2617)

    assert result.is_error
    assert text(result).endswith(
        "**Error `not_found`:** The CMS page of CSEN 401 – Example Programming Lab "
        "in Winter 2026 (`seasonId: 70`, current) was not found. Call "
        '`list_courses(season="all")` to see your courses in every season with '
        "their courseId and seasonId."
    )


@pytest.mark.parametrize(
    ("page", "ids"),
    [
        ("layout_changed", {}),
        # The CMS answered with another course or season than the one asked for.
        ("normal", {"courseid": 2618}),
        ("normal", {"seasonid": 65}),
    ],
)
def test_get_course_layout_changed(
    fake_cms: FakeCms, page: str, ids: dict[str, int]
) -> None:
    serve_course(fake_cms, page, **ids)

    result = call(dev_server(fake_cms), "get_course", course="CSEN 401")

    assert result.is_error
    assert text(result).endswith(
        "**Error `layout_changed`:** The CMS page changed and can't be read for "
        "now. The team has been alerted."
    )


@pytest.mark.parametrize("page", ["normal", "layout_changed"])
def test_each_course_page_parse_is_logged_with_numbers_only(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture, page: str
) -> None:
    serve_course(fake_cms, page)
    html = fixture(page, page="course_page")

    with caplog.at_level(logging.INFO, logger="giu_cms_mcp"):
        call(dev_server(fake_cms), "get_course", course="CSEN 401")

    [record] = [r for r in caplog.records if r.getMessage() == "course_page_parsed"]
    standard = logging.makeLogRecord({}).__dict__.keys() | {"message", "asctime"}
    extra = {k: v for k, v in record.__dict__.items() if k not in standard}
    assert extra.keys() == {"duration_ms", "chars", "tags"}
    assert all(type(value) is int for value in extra.values())
    assert extra["chars"] == len(html)
    assert 0 < extra["tags"] <= html.count("<")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"course": "PHYS 000"}, "matches only courses you dropped"),
        ({"course": "example"}, "**Error `ambiguous`:**"),
        ({"course": "CSEN 401", "season": 65}, "**Error `not_found`:**"),
    ],
)
def test_get_course_unresolved_course_reads_no_course_page(
    fake_cms: FakeCms, arguments: dict[str, Any], message: str
) -> None:
    serve_course(fake_cms, "normal")

    result = call(dev_server(fake_cms), "get_course", **arguments)

    assert result.is_error
    assert message in text(result)
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"]


def test_get_course_wrong_password_is_auth_invalid(fake_cms: FakeCms) -> None:
    serve_course(fake_cms, "normal")

    result = call(
        dev_server(fake_cms, "Wrong-Passw0rd!"), "get_course", course="CSEN 401"
    )

    assert result.is_error
    assert "**Error `auth_invalid`:**" in text(result)
    assert len(fake_cms.authenticate_messages()) == 1


def test_format_course_edge_cases() -> None:
    season = Season(season_id=70, title="", current=False, courses=())
    course = Course("", "Lab <b>*1*</b>", 1, 70, "Active")
    resolved = ResolvedCourse(course=course, season=season, note=None)

    def item(content_id: int, **fields: Any) -> ContentItem:
        defaults: dict[str, Any] = {
            "number": 1,
            "title": "Item",
            "type": "",
            "description": "",
            "file_url": None,
            "video_url": None,
            "links": (),
            "seen": None,
        }
        return ContentItem(content_id=content_id, **(defaults | fields))

    page = CoursePage(1, 70, "", "", "", "", ())
    assert format_course(resolved, page).split("\n\n") == [
        "## Lab \\<b>\\*1\\*\\</b> (`courseId: 1`) in season (`seasonId: 70`)",
        "### Announcements",
        "_No announcements._",
        "_No weeks._",
    ]

    week = Week(
        start=date(2026, 1, 5),
        announcement=" ",
        description="",
        items=(
            item(1, description="1. not a list", file_url="/Uploads/a/README"),
            item(2, description="# not a heading", links=("javascript:alert(1)",)),
            item(3, description="- not a list", video_url="javascript:alert(1)"),
            item(4, title="", links=("/Uploads/x y.pdf", "mailto:ta@example.com")),
        ),
    )
    page = CoursePage(1, 70, "", "", "", "<p></p>", (week,))
    assert format_course(resolved, page).split("\n\n")[3:] == [
        "### Week 2026-01-05",
        (
            "- **1. Item** (`README`) — `contentId: 1`\n"
            "  - 1\\. not a list\n"
            "- **1. Item** — `contentId: 2`\n"
            "  - \\# not a heading\n"
            "- **1. Item** — `contentId: 3`\n"
            "  - \\- not a list\n"
            "- **1.** — `contentId: 4`\n"
            "  - Link: <https://cms.giu-uni.de/Uploads/x%20y.pdf>\n"
            "  - Link: <mailto:ta@example.com>"
        ),
    ]
