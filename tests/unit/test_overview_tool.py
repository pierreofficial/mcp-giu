import re
from datetime import date, timedelta

import pytest
from fake_cms import FakeCms, Page
from tool_harness import (
    CMS,
    HTML,
    MemoryCache,
    MemoryHistory,
    call,
    dev_server,
    fixture,
    page_requests,
    text,
)

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.parsers.home import HOME_PATH
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.tools import overview

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

LAB = "CSEN 401 – Example Programming Lab (`courseId: 2617`)"
MATH = "MATH 000 – Example Mathematics (`courseId: 2618`)"
ERROR_PAGE = Page(body=fixture("does_not_exist", page="error_page"), headers=HTML)


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(overview, "today", lambda: date(2026, 12, 20))


def serve_page(
    fake_cms: FakeCms,
    course_id: int,
    announcements: str = "normal",
    titles: dict[str, str] | None = None,
) -> None:
    """Serve the normal course page as `course_id` in season 70, with the
    `announcements` fixture as its announcements block and item titles renamed
    by `titles`."""
    body = fixture("normal", page="course_page")
    old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
    assert old is not None
    body = body.replace(f"({old[1]})", f"({course_id})")
    body = re.sub(r'(HiddenFieldcourseid" value=")[0-9]+"', rf'\g<1>{course_id}"', body)
    block = fixture(announcements, page="announcements")
    body = re.sub(
        r'(content_desc">).*?(\n\s*</div>)',
        lambda m: m[1] + block + m[2],
        body,
        count=1,
        flags=re.DOTALL,
    )
    for title, renamed in (titles or {}).items():
        body = body.replace(title, renamed)
    fake_cms.pages[course_page_path(course_id, 70)] = Page(body=body, headers=HTML)


def serve_all(fake_cms: FakeCms) -> None:
    """Season 70 is current with courses 2617 and 2618; the feed has one
    notification a day from 2026-12-19 back to 2026-11-25."""
    for path, name, page in (
        (ALL_COURSES_PATH, "normal", "all_courses"),
        (NOTIFICATIONS_PATH, "normal", "notifications"),
        (HOME_PATH, "unseen_normal", "home"),
    ):
        fake_cms.pages[path] = Page(body=fixture(name, page=page), headers=HTML)
    serve_page(fake_cms, 2617)
    serve_page(fake_cms, 2618)


def part(body: str, name: str) -> str:
    """The text of the `### name` part, up to the next part."""
    found = re.search(rf"\n### {name}\n\n(.*?)(?=\n### |\Z)", body, re.DOTALL)
    assert found is not None, name
    return found[1]


def test_returns_the_four_parts_in_one_call(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)

    result = call(dev_server(fake_cms), "overview", days=30)

    assert not result.is_error
    body = text(result)
    assert body.startswith(
        "## Overview: the last 30 days (since 2026-11-20)\n\n"
        "Current season: Winter 2026 (`seasonId: 70`, current)\n\n### Notifications"
    )
    assert re.findall(r"^### .*", body, re.MULTILINE) == [
        "### Notifications",
        "### Unseen content",
        "### Announcement changes",
        "### Announcements",
    ]
    notifications = part(body, "Notifications")
    assert notifications.startswith(
        "- 2026-12-19 · **New Lab 25 manual** — `notificationId: 50125`\n"
    )
    assert len(re.findall(r"notificationId", notifications)) == 25
    assert part(body, "Unseen content").startswith(
        f"- **{LAB}**: 3 of 31 unseen\n"
        "  - **Project spec** (Project) → Week 2026-11-30 → `contentId: 5002`\n"
        "  - 2026-12-14 · **Lab 5 manual** (Lab manual, dr.example)\n"
    )
    # A course with unseen content that isn't a current course is still listed.
    assert "- **ENGL 000 – Example Writing (`courseId: 2619`)**: 12 of 12 unseen\n" in (
        body
    )
    # One request per page, the all-courses page first.
    assert page_requests(fake_cms) == [
        CMS + ALL_COURSES_PATH,
        CMS + course_page_path(2617, 70),
        CMS + course_page_path(2618, 70),
        CMS + NOTIFICATIONS_PATH,
        CMS + HOME_PATH,
    ]


def test_announcements_are_returned_as_staff_wrote_them(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)

    body = text(call(dev_server(fake_cms), "overview", days=30))

    announcements = part(body, "Announcements")
    assert announcements.startswith(f"#### {LAB}\n\n")
    # No date parsing: the quiz date stays as written, with nothing added.
    assert (
        "**Quiz 1** is on *Sunday 2026-12-27* at 10:00 in the lecture hall."
        in announcements
    )
    assert "| Dr. Example | Monday | 10:00 - 12:00 | C0.001 |" in announcements
    assert "deadline" not in body.lower()
    assert "**Week 2026-11-30 announcement:** Lab 5 moved to Tuesday." in (
        announcements
    )
    assert f"#### {MATH}\n\n" in announcements


def test_days_defaults_to_a_week_and_limits_each_part(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)

    body = text(call(dev_server(fake_cms), "overview"))

    assert body.startswith("## Overview: the last 7 days (since 2026-12-13)\n")
    notifications = part(body, "Notifications")
    ids = re.findall(r"notificationId: ([0-9]+)", notifications)
    assert ids == [str(n) for n in range(50125, 50118, -1)]
    unseen = part(body, "Unseen content")
    assert unseen.startswith(
        f"- **{LAB}**: 3 of 31 unseen\n"
        "  - 2026-12-14 · **Lab 5 manual** (Lab manual, dr.example)\n"
        "  - 1 more unseen in earlier weeks: "
        "`get_course(course=2617, season=70)`\n"
    )
    assert "  - 2026-12-13 · **Quiz 2** (Quiz, ta.example)\n" in unseen
    assert "Lecture 9" not in unseen
    # The week of 2026-11-30 ended before the period.
    assert "Week 2026-11-30 announcement" not in body
    assert "**Quiz 1** is on *Sunday 2026-12-27*" in part(body, "Announcements")


def test_one_day(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)

    body = text(call(dev_server(fake_cms), "overview", days=1))

    assert body.startswith("## Overview: the last day (since 2026-12-19)\n")
    assert re.findall(r"notificationId: ([0-9]+)", body) == ["50125"]


@pytest.mark.parametrize("days", [0, -1, 366])
def test_days_out_of_range_is_rejected_without_a_request(
    fake_cms: FakeCms, days: int
) -> None:
    result = call(dev_server(fake_cms), "overview", days=days)

    assert result.is_error
    message = text(result)
    assert "**Error `not_found`:** days must be a whole number from 1 to 365" in message
    assert page_requests(fake_cms) == []


def test_an_unseen_item_in_the_home_list_gets_its_date_and_teacher(
    fake_cms: FakeCms,
) -> None:
    serve_all(fake_cms)
    serve_page(fake_cms, 2617, titles={"Project spec": "Lab 5 manual"})

    body = text(call(dev_server(fake_cms), "overview"))

    # In an earlier week, but posted in the period.
    assert part(body, "Unseen content").startswith(
        f"- **{LAB}**: 3 of 31 unseen\n"
        "  - 2026-12-14 · **Lab 5 manual** (Project, dr.example) → Week 2026-11-30 "
        "→ `contentId: 5002`\n- "
    )


def test_notifications_link_to_the_course_pages_already_read(
    fake_cms: FakeCms,
) -> None:
    serve_all(fake_cms)
    serve_page(fake_cms, 2617, titles={"Project spec": "Lab 7 manual"})

    body = text(call(dev_server(fake_cms), "overview", days=30))

    assert (
        "- 2026-12-01 · **New Lab 7 manual** → Week 2026-11-30 → `contentId: 5002`"
    ) in part(body, "Notifications")
    assert len(page_requests(fake_cms)) == 5


def test_more_notifications_than_shown_point_to_get_notifications(
    fake_cms: FakeCms, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(overview, "NOTIFICATION_LIMIT", 5)
    serve_all(fake_cms)

    body = text(call(dev_server(fake_cms), "overview", days=30))

    notifications = part(body, "Notifications")
    assert len(re.findall(r"notificationId", notifications)) == 5
    assert notifications.endswith(
        "Showing the 5 newest of 25. For the rest: "
        '`get_notifications(since="2026-11-20", offset=5)`\n'
    )


def test_an_announcement_edit_shows_as_a_diff_once(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, history=history)
    first = text(call(server, "overview"))

    history.advance(timedelta(hours=26))
    serve_page(fake_cms, 2617, "edited")
    changed = text(call(server, "overview"))
    again = text(call(server, "overview"))

    assert part(first, "Announcement changes").startswith(
        "_Change tracking starts now:"
    )
    changes = part(changed, "Announcement changes")
    assert changes.startswith(
        f"**Changed since you last looked:** {LAB.split(' (')[0]} (see below)."
    )
    assert f"#### {LAB}\n\n**Changed since you last looked:**\n" in changes
    assert "- Dr. Example row: Monday → Wednesday\n" in changes
    assert "- Added: The quiz covers lectures 1 to 4." in changes
    assert MATH not in changes
    assert "**Quiz 1** is on *Tuesday 2026-12-29*" in part(changed, "Announcements")
    # Shown once: the next call has nothing new.
    assert "Changed since you last looked" not in again
    assert "Added: The quiz covers" not in again


def test_one_failing_course_is_shown_inline(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)
    fake_cms.pages[course_page_path(2618, 70)] = ERROR_PAGE

    result = call(dev_server(fake_cms), "overview")

    assert not result.is_error
    body = text(result)
    announcements = part(body, "Announcements")
    assert f"#### {MATH}\n\n**Error `not_found`:** The CMS page of MATH 000" in (
        announcements
    )
    assert "**Quiz 1** is on *Sunday 2026-12-27*" in announcements
    assert "notificationId: 50125" in body


def test_the_feed_and_home_page_failing_are_shown_inline(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)
    fake_cms.pages[NOTIFICATIONS_PATH] = ERROR_PAGE
    fake_cms.pages[HOME_PATH] = ERROR_PAGE

    result = call(dev_server(fake_cms), "overview")

    assert not result.is_error
    body = text(result)
    assert part(body, "Notifications").startswith("**Error `not_found`:**")
    assert part(body, "Unseen content").startswith("**Error `not_found`:**")
    assert "**Quiz 1** is on *Sunday 2026-12-27*" in part(body, "Announcements")


def test_every_read_failing_fails_the_call(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)
    for path in (
        NOTIFICATIONS_PATH,
        HOME_PATH,
        course_page_path(2617, 70),
        course_page_path(2618, 70),
    ):
        fake_cms.pages[path] = ERROR_PAGE

    result = call(dev_server(fake_cms), "overview")

    assert result.is_error
    assert (
        "**Error `not_found`:** The CMS page of CSEN 401 – Example Programming Lab"
    ) in text(result)


def test_wrong_password_fails_the_call(fake_cms: FakeCms) -> None:
    serve_all(fake_cms)

    result = call(dev_server(fake_cms, password="wrong"), "overview")

    assert result.is_error
    assert "**Error `auth_invalid`:**" in text(result)


def test_a_cached_overview_says_how_old_and_refresh_reads_again(
    fake_cms: FakeCms,
) -> None:
    serve_all(fake_cms)
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)
    fresh = text(call(server, "overview"))

    cache.advance(timedelta(minutes=5))
    cached = text(call(server, "overview"))
    assert len(page_requests(fake_cms)) == 5
    refreshed = text(call(server, "overview", refresh=True))

    assert "_Cached" not in fresh
    assert cached.endswith(
        "\n\n_Cached 5 min ago. Use refresh: true for a fresh copy._"
    )
    assert "_Cached" not in refreshed
    assert len(page_requests(fake_cms)) == 10
