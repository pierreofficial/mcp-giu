import asyncio
import re
from datetime import date, datetime

import pytest
from fake_cms import FakeCms, Page
from mcp.server.mcpserver.exceptions import ToolError
from tool_harness import (
    CMS,
    HTML,
    MemoryCache,
    fake_user,
    fixture,
    page_requests,
)

from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.config import Secret
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import (
    ContentItem,
    CoursePage,
    Week,
    course_page_path,
)
from giu_cms_mcp.parsers.notifications import Notification, parse_notifications
from giu_cms_mcp.tools.notification_links import (
    Link,
    LinkedNotifications,
    link_notification,
    link_notifications,
    link_title,
    notification_line,
    week_date,
)
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def item(content_id: int, title: str) -> ContentItem:
    return ContentItem(
        content_id=content_id,
        number=1,
        title=title,
        type="Lab",
        description="",
        file_url=None,
        video_url=None,
        links=(),
        seen=None,
    )


def week(start: date, *items: ContentItem) -> Week:
    return Week(start=start, announcement="", description="", items=items)


def course_page(*weeks: Week, course_id: int = 2617, season_id: int = 70) -> CoursePage:
    return CoursePage(
        course_id=course_id,
        season_id=season_id,
        code="CSEN 401",
        name="Example Programming Lab",
        season_title="Winter 2026",
        announcements_html="",
        weeks=weeks,
    )


def notification(
    title: str,
    type: str = "Content",
    details: str = "",
    *,
    course_id: int = 2617,
    season_id: int = 70,
) -> Notification:
    return Notification(
        notification_id=5678,
        title=title,
        type=type,
        details=details,
        posted_at=datetime(2026, 12, 1, 9, 30),
        poster="Example TA",
        course_code="CSEN 401",
        course_name="Example Programming Lab",
        course_id=course_id,
        season_id=season_id,
    )


PAGE = course_page(
    week(date(2026, 11, 30), item(1234, "Lab 5 manual"), item(1235, "Lab 5 solution")),
    week(date(2026, 11, 23), item(1200, "Tutorial 8"), item(1201, "Quiz")),
    week(date(2026, 11, 16), item(1100, "Quiz")),
)


# Matching --------------------------------------------------------------------


def test_a_matching_notification_links_to_its_week_and_content_id() -> None:
    link = link_notification(notification("Lab 5 manual"), PAGE)

    assert link == Link(date(2026, 11, 30), 1234)


def test_titles_match_with_whitespace_collapsed_and_case_ignored() -> None:
    assert link_notification(notification("  lab 5\tMANUAL "), PAGE) == Link(
        date(2026, 11, 30), 1234
    )


def test_a_notification_with_no_match_stays_unlinked() -> None:
    assert link_notification(notification("Lab 6 manual"), PAGE) is None
    # A title that only starts like an item's is no match either.
    assert link_notification(notification("Lab 5"), PAGE) is None


def test_several_candidates_leave_the_notification_unlinked() -> None:
    assert link_notification(notification("Quiz"), PAGE) is None


def test_another_course_or_season_is_never_matched() -> None:
    assert link_notification(notification("Lab 5 manual", course_id=2618), PAGE) is None
    assert link_notification(notification("Lab 5 manual", season_id=65), PAGE) is None


def test_a_week_notification_links_to_the_week_in_its_details() -> None:
    added = "Week: 11/23/2026 was added to course: (|CSEN 401|) Example (2617)"

    assert link_notification(notification("New week added", "Week", added), PAGE) == (
        Link(date(2026, 11, 23))
    )


@pytest.mark.parametrize(
    "details",
    [
        "Week: 12/13/2026 was added to course: (|CSEN 401|) Example (2617)",
        "Week: 13/45/2026 was added",
        "A week was added",
    ],
    ids=["no_such_week", "invalid_date", "no_date"],
)
def test_a_week_notification_without_its_week_stays_unlinked(details: str) -> None:
    assert (
        link_notification(notification("New week added", "Week", details), PAGE) is None
    )


def test_an_announcement_is_never_linked() -> None:
    assert link_notification(notification("Lab 5 manual", "Announcement"), PAGE) is None


def test_week_date_reads_month_first() -> None:
    assert week_date("Week: 12/6/2026 was added to course: x") == date(2026, 12, 6)


def test_link_title_matches_a_title_without_a_notification() -> None:
    assert link_title(PAGE, "Lab 5 solution") == Link(date(2026, 11, 30), 1235)
    assert link_title(PAGE, "Quiz") is None
    assert link_title(PAGE, " ") is None


# Lines -----------------------------------------------------------------------


def test_a_linked_content_notification_line() -> None:
    line = notification_line(
        notification("Lab 5 manual"), Link(date(2026, 11, 30), 1234)
    )

    assert line == (
        "- 2026-12-01 · **New Lab 5 manual** → Week 2026-11-30 → `contentId: 1234`"
    )


def test_a_linked_week_notification_line() -> None:
    line = notification_line(
        notification("New week added", "Week"), Link(date(2026, 11, 30))
    )

    assert line == "- 2026-12-01 · **New week added** → Week 2026-11-30"


def test_an_unlinked_line_keeps_its_title_and_notification_id() -> None:
    line = notification_line(notification("Update: *Quiz* moved", "Announcement"), None)

    assert line == r"- 2026-12-01 · **Update: \*Quiz\* moved** — `notificationId: 5678`"


# Reading course pages --------------------------------------------------------


def serve_all_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )


def serve_course_page(fake_cms: FakeCms, course_id: int, season_id: int) -> None:
    """The normal course page at `course_id` and `season_id`, with its "Project
    spec" (`contentId` 5002, week 2026-11-30) renamed "Lab 25 manual"."""
    body = fixture("normal", page="course_page")
    old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
    assert old is not None
    body = body.replace(f"({old[1]})", f"({course_id})")
    for name, value in (("courseid", course_id), ("seasonid", season_id)):
        body = re.sub(rf'(HiddenField{name}" value=")[0-9]+"', rf'\g<1>{value}"', body)
    body = body.replace("2 - Project spec", "2 - Lab 25 manual")
    fake_cms.pages[course_page_path(course_id, season_id)] = Page(
        body=body, headers=HTML
    )


def feed() -> list[Notification]:
    """The synthetic feed: courses 2617 and 2618 are the student's current
    courses, 2619 isn't in their course list."""
    return parse_notifications(fixture("normal", page="notifications"))


def nt_hash_bytes(password: str) -> bytes:
    return bytes.fromhex(nt_hash_from_password(Secret(password)).get_secret_value())


def run(user: UserContext, notifications: list[Notification]) -> LinkedNotifications:
    return asyncio.run(link_notifications(user, notifications))


def test_links_the_feed_reading_each_course_page_once(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_course_page(fake_cms, 2617, 70)
    fake_cms.pages[course_page_path(2618, 70)] = Page(status=503, body="Busy")
    notifications = feed()

    linked = run(fake_user(fake_cms), notifications)

    assert len(linked.links) == len(notifications)
    found = {
        (n.course_id, n.type, n.title): link
        for n, link in zip(notifications, linked.links, strict=True)
        if link is not None
    }
    assert found == {(2617, "Content", "Lab 25 manual"): Link(date(2026, 11, 30), 5002)}
    assert len(linked.errors) == 1
    assert linked.errors[0].startswith("**Error `cms_unavailable`:**")
    assert linked.cached_age is None
    # 2619 isn't one of the student's courses: its page isn't requested.
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{course_page_path(2617, 70)}",
        f"{CMS}{course_page_path(2618, 70)}",
    ]


def test_a_second_call_uses_the_cached_pages(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_course_page(fake_cms, 2617, 70)
    serve_course_page(fake_cms, 2618, 70)
    cache = MemoryCache()
    notifications = feed()
    run(fake_user(fake_cms, cache=cache), notifications)
    requests = len(page_requests(fake_cms))

    linked = run(fake_user(fake_cms, cache=cache), notifications)

    assert len(page_requests(fake_cms)) == requests
    assert linked.cached_age is not None
    assert not linked.errors


def test_nothing_is_read_when_nothing_can_link(fake_cms: FakeCms) -> None:
    announcements = [n for n in feed() if n.type == "Announcement"]

    linked = run(fake_user(fake_cms), announcements)

    assert linked == LinkedNotifications((None,) * len(announcements), (), None)
    assert page_requests(fake_cms) == []


def test_a_rejected_password_fails(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    rejecting = FakeCms(nt_hash_bytes("Another-Passw0rd!"))

    with pytest.raises(ToolError, match="auth_invalid"):
        run(fake_user(rejecting), feed())


def test_a_rejected_password_on_a_course_page_fails(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_course_page(fake_cms, 2617, 70)
    cache = MemoryCache()
    notifications = feed()
    run(
        fake_user(fake_cms, cache=cache),
        [n for n in notifications if n.course_id == 2617],
    )
    rejecting = FakeCms(nt_hash_bytes("Another-Passw0rd!"))

    # The course list and 2617's page come from the cache; 2618's page is rejected.
    with pytest.raises(ToolError, match="auth_invalid"):
        run(fake_user(rejecting, cache=cache), notifications)
