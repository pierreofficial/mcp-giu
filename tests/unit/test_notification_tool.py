import pytest
from fake_cms import FakeCms, Page
from tool_harness import CMS, HTML, call, dev_server, fixture, page_requests, text

from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.parsers.notification import notification_path

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def serve(fake_cms: FakeCms, notification_id: int, name: str) -> None:
    fake_cms.pages[notification_path(notification_id)] = Page(
        body=fixture(name, page="notification"), headers=HTML
    )


def test_shows_the_notification_with_one_allow_listed_get(fake_cms: FakeCms) -> None:
    serve(fake_cms, 50123, "normal")

    result = call(dev_server(fake_cms), "get_notification", id=50123)

    assert not result.is_error
    assert text(result) == (
        "## Update: Announcement\n"
        "\n"
        "- Summary: Announcement\n"
        "- Flag: Normal\n"
        "- `notificationId: 50123`\n"
        "\n"
        "### Details\n"
        "\n"
        "Announcement was updated in course: '(\\|ENGL 000\\|) Example Writing (2619)'"
    )
    url = f"{CMS}/apps/student/NotificationStn.aspx?id=50123"
    assert page_requests(fake_cms) == [url]
    assert {r.method for r in fake_cms.requests} == {"GET"}
    check_request("GET", url)


def test_empty_fields_are_left_out_and_details_say_so(fake_cms: FakeCms) -> None:
    serve(fake_cms, 50125, "empty")

    body = text(call(dev_server(fake_cms), "get_notification", id=50125))

    assert body == (
        "## Update: Announcement\n"
        "\n"
        "- `notificationId: 50125`\n"
        "\n"
        "### Details\n"
        "\n"
        "_No details._"
    )


def test_edge_details_are_converted_and_escaped(fake_cms: FakeCms) -> None:
    serve(fake_cms, 50126, "edge")

    body = text(call(dev_server(fake_cms), "get_notification", id=50126))

    assert body.startswith("## Reminder: \\*Quiz 1\\* & \\[Lab\\] \\_grades\\_ for ")
    assert "- Summary: Content\n- Flag: Important\n" in body
    assert "Dear students, **Quiz 1** grades are # out. إعلان تجريبي" in body
    assert (
        "[the course page](https://cms.giu-uni.de/apps/student/"
        "CourseViewStn.aspx?id=2620&sid=70)"
    ) in body
    assert "| Group | Room |" in body
    assert "T1 \\| A" in body
    assert "alert" not in body
    assert "<" not in body


def test_unknown_id_is_not_found(fake_cms: FakeCms) -> None:
    fake_cms.pages[notification_path(99999)] = Page(
        body=fixture("does_not_exist", page="error_page"), headers=HTML
    )

    result = call(dev_server(fake_cms), "get_notification", id=99999)

    assert result.is_error
    assert (
        "**Error `not_found`:** No notification with `notificationId: 99999` was "
        "found. Call `get_notifications()` to see your notifications with their "
        "notificationId."
    ) in text(result)
    assert len(page_requests(fake_cms)) == 1


@pytest.mark.parametrize("notification_id", [0, -5])
def test_invalid_id_fails_without_a_request(
    fake_cms: FakeCms, notification_id: int
) -> None:
    result = call(dev_server(fake_cms), "get_notification", id=notification_id)

    assert result.is_error
    assert "**Error `not_found`:** id must be a notificationId" in text(result)
    assert fake_cms.requests == []


@pytest.mark.parametrize(
    ("page", "error"),
    [
        (
            Page(body=fixture("layout_changed", page="notification"), headers=HTML),
            "**Error `layout_changed`:** The CMS page changed",
        ),
        (
            Page(body=fixture("normal", page="notification"), headers=HTML),
            "**Error `layout_changed`:** The CMS page changed",
        ),
        (Page(status=503, body="Busy"), "**Error `cms_unavailable`:**"),
    ],
    ids=["layout_changed", "other-id", "cms_unavailable"],
)
def test_page_errors(fake_cms: FakeCms, page: Page, error: str) -> None:
    fake_cms.pages[notification_path(50124)] = page

    result = call(dev_server(fake_cms), "get_notification", id=50124)

    assert result.is_error
    assert error in text(result)


def test_wrong_password_fails_the_call(fake_cms: FakeCms) -> None:
    serve(fake_cms, 50123, "normal")

    result = call(dev_server(fake_cms, password="wrong"), "get_notification", id=50123)

    assert result.is_error
    assert "**Error `auth_invalid`:**" in text(result)
