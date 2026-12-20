import re

import pytest
from fake_cms import FakeCms, Page
from tool_harness import CMS, HTML, call, dev_server, fixture, page_requests, text

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import course_page_path

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

WINTER = "Winter 2026 (`seasonId: 70`, current)"


def serve_all_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )


def serve_page(
    fake_cms: FakeCms, course_id: int, season_id: int, announcements: str
) -> None:
    """Serve the normal course page at `course_id` and `season_id`, with the
    announcements block replaced by the `announcements` fixture."""
    body = fixture("normal", page="course_page")
    old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
    assert old is not None
    body = body.replace(f"({old[1]})", f"({course_id})")
    for name, value in (("courseid", course_id), ("seasonid", season_id)):
        body = re.sub(rf'(HiddenField{name}" value=")[0-9]+"', rf'\g<1>{value}"', body)
    block = fixture(announcements, page="announcements")
    body = re.sub(
        r'(content_desc">).*?(\n\s*</div>)',
        lambda m: m[1] + block + m[2],
        body,
        count=1,
        flags=re.DOTALL,
    )
    fake_cms.pages[course_page_path(course_id, season_id)] = Page(
        body=body, headers=HTML
    )


def test_returns_every_current_course_in_one_call(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2617, 70, "normal")
    serve_page(fake_cms, 2618, 70, "edge")

    result = call(dev_server(fake_cms), "get_announcements")

    assert not result.is_error
    body = text(result)
    assert body.startswith(
        f"## Announcements in {WINTER}\n"
        "\n"
        "### CSEN 401 – Example Programming Lab (`courseId: 2617`)\n"
        "\n"
        "#### Course announcements\n"
        "\n"
        "**Quiz 1** is on *Sunday 2026-12-27*"
    )
    assert (
        "| TA | Day | Time | Room |\n"
        "|---|---|---|---|\n"
        "| Dr. Example | Monday | 10:00 - 12:00 | C0.001 |\n"
    ) in body
    assert (
        "### MATH 000 – Example Mathematics (`courseId: 2618`)\n\n#### إعلان هام\n"
    ) in body
    assert "| Group | Day | Slots |\n|---|---|---|\n" in body
    assert body.index("courseId: 2617") < body.index("courseId: 2618")
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{course_page_path(2617, 70)}",
        f"{CMS}{course_page_path(2618, 70)}",
    ]


def test_empty_section_says_no_announcements_and_dropped_courses_are_skipped(
    fake_cms: FakeCms,
) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2501, 65, "empty")

    result = call(dev_server(fake_cms), "get_announcements", season="65")

    assert not result.is_error
    assert text(result) == (
        "## Announcements in Spring 2026 (`seasonId: 65`)\n"
        "\n"
        "### CSEN 301 – Example Data Structures (`courseId: 2501`)\n"
        "\n"
        "_No announcements._"
    )
    # PHYS 000 (2502) is Canceled in season 65: its page isn't requested.
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{course_page_path(2501, 65)}",
    ]


@pytest.mark.parametrize(
    ("page", "error"),
    [
        (
            Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            (
                "**Error `not_found`:** The CMS page of MATH 000 – Example Mathematics "
                f"in {WINTER} was not found."
            ),
        ),
        (
            Page(body=fixture("layout_changed", page="course_page"), headers=HTML),
            "**Error `layout_changed`:** The CMS page changed",
        ),
        (Page(status=503, body="Busy"), "**Error `cms_unavailable`:**"),
    ],
    ids=["not_found", "layout_changed", "cms_unavailable"],
)
def test_one_failing_course_is_shown_inline_and_the_others_returned(
    fake_cms: FakeCms, page: Page, error: str
) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2617, 70, "normal")
    fake_cms.pages[course_page_path(2618, 70)] = page

    result = call(dev_server(fake_cms), "get_announcements")

    assert not result.is_error
    body = text(result)
    assert "| TA | Day | Time | Room |" in body
    section = body.split("### MATH 000 – Example Mathematics (`courseId: 2618`)\n\n")
    assert len(section) == 2
    assert section[1].startswith(error)


def test_every_course_failing_fails_the_call(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    error_page = Page(body=fixture("does_not_exist", page="error_page"), headers=HTML)
    fake_cms.pages[course_page_path(2617, 70)] = error_page
    fake_cms.pages[course_page_path(2618, 70)] = error_page

    result = call(dev_server(fake_cms), "get_announcements")

    assert result.is_error
    assert (
        "**Error `not_found`:** The CMS page of CSEN 401 – Example Programming Lab"
    ) in text(result)
    assert "MATH 000" not in text(result)


def test_wrong_password_fails_the_call(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)

    result = call(dev_server(fake_cms, password="wrong"), "get_announcements")

    assert result.is_error
    assert "**Error `auth_invalid`:**" in text(result)


def test_one_course_returns_only_that_course(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2617, 70, "normal")
    serve_page(fake_cms, 2618, 70, "edge")

    result = call(dev_server(fake_cms), "get_announcements", course="CSEN 401")

    assert not result.is_error
    assert text(result).startswith(
        "## Announcements: CSEN 401 – Example Programming Lab (`courseId: 2617`) "
        f"in {WINTER}\n"
        "\n"
        "### Course announcements\n"
        "\n"
    )
    assert "| TA | Day | Time | Room |\n|---|---|---|---|\n" in text(result)
    assert page_requests(fake_cms) == [
        f"{CMS}{ALL_COURSES_PATH}",
        f"{CMS}{course_page_path(2617, 70)}",
    ]


def test_one_course_in_an_older_season_carries_the_season_note(
    fake_cms: FakeCms,
) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2501, 65, "empty")

    result = call(dev_server(fake_cms), "get_announcements", course=2501)

    assert not result.is_error
    blocks = text(result).split("\n\n")
    assert blocks[0] == (
        "## Announcements: CSEN 301 – Example Data Structures (`courseId: 2501`) "
        "in Spring 2026 (`seasonId: 65`)"
    )
    assert len(blocks) == 3
    assert "seasonId: 65" in blocks[1]
    assert blocks[2] == "_No announcements._"


def test_one_course_not_found(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)

    result = call(dev_server(fake_cms), "get_announcements", course="NOPE 999")

    assert result.is_error
    assert "**Error `not_found`:** No course matches" in text(result)


@pytest.mark.parametrize("season", ["soon", 0, -3, "all", " "])
def test_invalid_season_is_not_found_without_a_request(
    fake_cms: FakeCms, season: object
) -> None:
    result = call(dev_server(fake_cms), "get_announcements", season=season)

    assert result.is_error
    assert '**Error `not_found`:** season must be "current" or a seasonId' in text(
        result
    )
    assert page_requests(fake_cms) == []


def test_unknown_season_is_not_found(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)

    result = call(dev_server(fake_cms), "get_announcements", season=99)

    assert result.is_error
    assert "**Error `not_found`:** You have no courses in season 99." in text(result)
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"]


def test_no_current_season_asks_for_a_season_id(fake_cms: FakeCms) -> None:
    body = fixture("normal", page="all_courses")
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=body.replace(">Current Season<", "><"), headers=HTML
    )

    result = call(dev_server(fake_cms), "get_announcements")

    assert result.is_error
    assert "doesn't mark any of your seasons as current" in text(result)


def test_get_course_puts_announcement_headings_under_its_section(
    fake_cms: FakeCms,
) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2617, 70, "normal")

    result = call(dev_server(fake_cms), "get_course", course=2617, season=70)

    assert not result.is_error
    assert "### Announcements\n\n#### Course announcements\n\n" in text(result)
