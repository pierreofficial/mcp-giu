import re

import pytest
from fake_cms import FakeCms, Page
from tool_harness import CMS, HTML, call, dev_server, fixture, page_requests, text

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FEED = f"{CMS}{NOTIFICATIONS_PATH}"
ROW = re.compile(r"^\| \d{4}-\d\d-\d\d \d\d:\d\d \|", re.MULTILINE)


def serve_feed(fake_cms: FakeCms, name: str = "normal") -> None:
    fake_cms.pages[NOTIFICATIONS_PATH] = Page(
        body=fixture(name, page="notifications"), headers=HTML
    )


def serve_all_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )


def ids(body: str) -> list[int]:
    return [int(i) for i in re.findall(r"`notificationId: (\d+)`", body)]


def test_shows_the_newest_20_rows_and_the_next_call(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications")

    assert not result.is_error
    body = text(result)
    assert body.startswith(
        "## Notifications, newest first\n"
        "\n"
        "| Date | Type | Title | Course | Posted by | notificationId |\n"
        "|---|---|---|---|---|---|\n"
        "| 2026-12-19 14:05 | Content | Lab 25 manual | CSEN 401 – Example "
        "Programming Lab (`courseId: 2617`, `seasonId: 70`) | dr.example | "
        "`notificationId: 50125` |\n"
    )
    assert len(ROW.findall(body)) == 20
    assert ids(body) == list(range(50125, 50105, -1))
    assert body.endswith(
        "\n\n---\nShowing notifications 1–20 of 25. "
        "Next: `get_notifications(offset=20)`"
    )
    assert page_requests(fake_cms) == [FEED]


def test_next_call_returns_the_last_chunk(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    body = text(call(dev_server(fake_cms), "get_notifications", offset=20))

    assert ids(body) == list(range(50105, 50100, -1))
    assert body.endswith(
        "---\nShowing notifications 21–25 of 25. End of notifications."
    )


def test_limit_chunks_and_carries_into_the_next_call(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    body = text(call(dev_server(fake_cms), "get_notifications", limit=10, offset=10))

    assert ids(body) == list(range(50115, 50105, -1))
    assert body.endswith(
        "Showing notifications 11–20 of 25. "
        "Next: `get_notifications(limit=10, offset=20)`"
    )


def test_one_row_chunk_names_the_notification(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    body = text(call(dev_server(fake_cms), "get_notifications", limit=1, offset=24))

    assert ids(body) == [50101]
    assert body.endswith("Showing notification 25 of 25. End of notifications.")


def test_type_filter_ignores_case_and_carries_into_the_next_call(
    fake_cms: FakeCms,
) -> None:
    serve_feed(fake_cms)

    body = text(
        call(dev_server(fake_cms), "get_notifications", type=" announcement ", limit=3)
    )

    assert "_Filtered by type announcement._" in body
    assert all(
        row.split(" | ")[1] == "Announcement"
        for row in body.splitlines()
        if ROW.match(row)
    )
    assert len(ROW.findall(body)) == 3
    assert (
        'of 9. Next: `get_notifications(type="announcement", limit=3, offset=3)`'
        in body
    )


def test_since_keeps_rows_from_that_day_on(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    body = text(call(dev_server(fake_cms), "get_notifications", since="2026-12-15"))

    assert "_Filtered by since 2026-12-15._" in body
    dates = [row[2:12] for row in body.splitlines() if ROW.match(row)]
    assert dates and min(dates) >= "2026-12-15"
    assert dates[0] == "2026-12-19"
    assert body.endswith(
        f"Showing notifications 1–{len(dates)} of {len(dates)}. End of notifications."
    )
    # 2026-12-14 has a row, so the filter is what stopped the list.
    assert "2026-12-14" in text(
        call(dev_server(fake_cms), "get_notifications", offset=4)
    )


def test_course_filter_resolves_the_course_and_keeps_its_rows(
    fake_cms: FakeCms,
) -> None:
    serve_all_courses(fake_cms)
    serve_feed(fake_cms)

    body = text(
        call(
            dev_server(fake_cms),
            "get_notifications",
            course="math 000",
            since="2026-11-01",
            limit=5,
        )
    )

    assert (
        "_Filtered by course MATH 000 – Example Mathematics (`courseId: 2618`), "
        "since 2026-11-01._"
    ) in body
    assert ids(body) == [50124, 50121, 50118, 50115, 50112]
    assert body.endswith(
        "Showing notifications 1–5 of 8. Next: "
        '`get_notifications(course=2618, since="2026-11-01", limit=5, offset=5)`'
    )
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}", FEED]


def test_ambiguous_course_lists_the_matches_without_reading_the_feed(
    fake_cms: FakeCms,
) -> None:
    serve_all_courses(fake_cms)
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications", course="example")

    assert result.is_error
    assert "**Error `ambiguous`:**" in text(result)
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"]


def test_unknown_course_is_not_found(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications", course="CHEM 999")

    assert result.is_error
    assert "**Error `not_found`:** No course matches `CHEM 999`." in text(result)


def test_filters_matching_nothing_describe_the_feed(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications", type="Quiz")

    assert not result.is_error
    assert text(result) == (
        "## Notifications, newest first\n"
        "\n"
        "_Filtered by type Quiz._\n"
        "\n"
        "No notifications match these filters. Your feed has 25 notifications "
        "from 2026-11-25 to 2026-12-19, of types: Announcement, Content, Week."
    )


def test_empty_feed_says_so(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms, "empty")

    result = call(dev_server(fake_cms), "get_notifications", type="Week")

    assert not result.is_error
    assert text(result) == (
        "## Notifications, newest first\n\nNo notifications in your feed."
    )


def test_edge_text_is_escaped_in_one_row(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms, "edge")

    body = text(call(dev_server(fake_cms), "get_notifications"))

    assert (
        "| 2027-01-02 00:00 | Content | Lab \\| Tutorial \\*2\\* \\<draft> \\[v2\\] | "
        "DMET000 – Example Media (Lab \\| Tutorial) (`courseId: 3001`, "
        "`seasonId: 71`) | ta_sample | `notificationId: 60003` |"
    ) in body
    assert "| 2026-12-31 12:30 | Announcement | إعلان هام عن الامتحان |" in body
    assert body.endswith("Showing notifications 1–3 of 3. End of notifications.")


def test_offset_past_the_end_is_not_found(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications", type="Week", offset=50)

    assert result.is_error
    assert (
        "**Error `not_found`:** offset 50 is past the end: 8 notifications match. "
        'Call `get_notifications(type="Week")` to start from the newest.'
    ) in text(result)


@pytest.mark.parametrize(
    ("arguments", "error"),
    [
        ({"since": "yesterday"}, "since must be a date written YYYY-MM-DD"),
        ({"since": "2026-12-1"}, "since must be a date written YYYY-MM-DD"),
        ({"since": "2026-02-30"}, "since must be a date written YYYY-MM-DD"),
        ({"type": "  "}, "type must be a notification type"),
        ({"limit": 0}, "limit must be a whole number of rows, 1 or more"),
        ({"offset": -1}, "offset must be a whole number of rows to skip"),
        ({"course": " "}, "course must be a course code"),
    ],
)
def test_invalid_arguments_fail_without_a_request(
    fake_cms: FakeCms, arguments: dict[str, object], error: str
) -> None:
    serve_all_courses(fake_cms)
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms), "get_notifications", **arguments)

    assert result.is_error
    assert f"**Error `not_found`:** {error}" in text(result)
    assert page_requests(fake_cms) == []


@pytest.mark.parametrize(
    ("page", "error"),
    [
        (
            Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            "**Error `not_found`:** The CMS notifications page was not found.",
        ),
        (
            Page(body=fixture("layout_changed", page="notifications"), headers=HTML),
            "**Error `layout_changed`:** The CMS page changed",
        ),
        (Page(status=503, body="Busy"), "**Error `cms_unavailable`:**"),
    ],
    ids=["not_found", "layout_changed", "cms_unavailable"],
)
def test_feed_errors(fake_cms: FakeCms, page: Page, error: str) -> None:
    fake_cms.pages[NOTIFICATIONS_PATH] = page

    result = call(dev_server(fake_cms), "get_notifications")

    assert result.is_error
    assert error in text(result)


def test_wrong_password_fails_the_call(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)

    result = call(dev_server(fake_cms, password="wrong"), "get_notifications")

    assert result.is_error
    assert "**Error `auth_invalid`:**" in text(result)
