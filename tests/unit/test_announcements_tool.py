import asyncio
import re
from datetime import timedelta

import pytest
from fake_cms import FakeCms, Page
from sqlalchemy.exc import OperationalError
from tool_harness import (
    CMS,
    HTML,
    MemoryCache,
    MemoryHistory,
    call,
    dev_server,
    fake_user,
    fixture,
    page_requests,
    text,
)

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.store.announcements import SinceLastLooked
from giu_cms_mcp.tools.course_arg import resolve_course
from giu_cms_mcp.tools.courses import read_course_page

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


# T045: what changed since the student last looked.

HEADING = (
    "## Announcements: CSEN 401 – Example Programming Lab (`courseId: 2617`) "
    "in Winter 2026 (`seasonId: 70`, current)\n\n"
)
STARTS_NOW = (
    "_Change tracking starts now: later edits to these announcements will show "
    "here as changes._"
)
CHANGES = (
    "**Changed since you last looked:**\n"
    "\n"
    "Seen 2026-12-02 11:00 UTC:\n"
    "\n"
    "- Changed: **Quiz 1** is on *Sunday 2026-12-27* at 10:00 in the lecture hall."
    " → **Quiz 1** is on *Tuesday 2026-12-29* at 10:00 in the lecture hall.\n"
    "- Dr. Example row: Monday → Wednesday\n"
    "- Added: The quiz covers lectures 1 to 4.\n"
    "\n"
    "**Current announcements:**\n"
    "\n"
)


def serve_courses(fake_cms: FakeCms) -> None:
    serve_all_courses(fake_cms)
    serve_page(fake_cms, 2617, 70, "normal")
    serve_page(fake_cms, 2618, 70, "edge")


def test_first_look_stores_a_baseline_and_shows_no_diff(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()

    body = text(
        call(dev_server(fake_cms, history=history), "get_announcements", course=2617)
    )

    assert body.startswith(
        HEADING + STARTS_NOW + "\n\n### Course announcements\n\n**Quiz 1** is on "
    )
    (versions,) = history.versions.values()
    assert [v.diff for v in versions] == [None]


def test_an_edit_shows_as_a_dated_diff_once(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, history=history)
    call(server, "get_announcements", course=2617)

    history.advance(timedelta(hours=26))
    serve_page(fake_cms, 2617, 70, "edited")
    changed = text(call(server, "get_announcements", course=2617))
    again = text(call(server, "get_announcements", course=2617))

    assert changed.startswith(
        HEADING + CHANGES + "### Course announcements\n\n**Quiz 1** is on *Tuesday"
    )
    assert "- The quiz covers lectures 1 to 4." in changed
    # Already shown, and the same page again stores no new version.
    assert again.startswith(
        HEADING + "_No changes since you last looked._\n\n### Course announcements\n"
    )
    assert [v.diff is None for v in history.versions["dev", 2617, 70]] == [True, False]


def test_every_change_since_the_last_look_is_listed_in_order(
    fake_cms: FakeCms,
) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, history=history)
    call(server, "get_announcements", course=2617)
    for block, hours in (("edited", 2), ("normal", 3)):
        history.advance(timedelta(hours=hours))
        serve_page(fake_cms, 2617, 70, block)
        # get_course reads the page too: it stores the version but doesn't
        # count as looking at the announcements.
        assert not call(server, "get_course", course=2617).is_error

    body = text(call(server, "get_announcements", course=2617))

    assert "Seen 2026-12-01 11:00 UTC:\n\n- Changed: **Quiz 1** is on *Sunday" in body
    assert "Seen 2026-12-01 14:00 UTC:\n\n- Changed: **Quiz 1** is on *Tuesday" in body
    assert body.index("11:00 UTC") < body.index("14:00 UTC")
    assert "- Removed: The quiz covers lectures 1 to 4." in body
    assert len(history.versions["dev", 2617, 70]) == 3


def test_all_courses_lead_with_a_summary_of_what_changed(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, history=history)

    first = text(call(server, "get_announcements"))
    history.advance(timedelta(hours=26))
    serve_page(fake_cms, 2617, 70, "edited")
    changed = text(call(server, "get_announcements"))
    unchanged = text(call(server, "get_announcements"))

    winter = "## Announcements in Winter 2026 (`seasonId: 70`, current)\n\n"
    assert first.startswith(
        winter + STARTS_NOW + "\n\n### CSEN 401 – Example Programming Lab"
    )
    assert STARTS_NOW not in first[len(winter) + len(STARTS_NOW) :]
    assert changed.startswith(
        winter
        + "**Changed since you last looked:** CSEN 401 – Example Programming Lab "
        "(see below).\n"
        "\n"
        "### CSEN 401 – Example Programming Lab (`courseId: 2617`)\n"
        "\n" + CHANGES + "#### Course announcements\n"
    )
    # The unchanged course has no change block of its own.
    math = changed[changed.index("### MATH 000") :]
    assert "since you last looked" not in math
    assert unchanged.startswith(
        winter + "_No changes since you last looked._\n\n### CSEN 401"
    )


def test_a_new_course_says_tracking_starts_for_it(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, history=history)
    call(server, "get_announcements", course=2617)

    body = text(call(server, "get_announcements"))

    assert body.startswith(
        "## Announcements in Winter 2026 (`seasonId: 70`, current)\n"
        "\n"
        "_No changes since you last looked._\n"
        "\n"
        "_Change tracking starts now for 1 more course._\n"
        "\n"
        "### CSEN 401"
    )


def test_a_cached_page_is_not_fetched_again_and_stores_nothing(
    fake_cms: FakeCms,
) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()
    server = dev_server(fake_cms, cache=MemoryCache(), history=history)
    call(server, "get_announcements", course=2617)

    serve_page(fake_cms, 2617, 70, "edited")
    cached = text(call(server, "get_announcements", course=2617))
    assert len(history.versions["dev", 2617, 70]) == 1
    history.advance(timedelta(hours=26))
    refreshed = text(call(server, "get_announcements", course=2617, refresh=True))

    assert "_No changes since you last looked._" in cached
    assert "**Quiz 1** is on *Sunday" in cached
    assert refreshed.startswith(HEADING + CHANGES)
    assert page_requests(fake_cms).count(f"{CMS}{course_page_path(2617, 70)}") == 2


def test_each_student_has_their_own_history(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)
    history = MemoryHistory()

    async def read(user_id: str) -> None:
        user = fake_user(fake_cms, user_id, history=history)
        resolved = await resolve_course(user, 2617, 70)
        await read_course_page(user, resolved.course, resolved.season)

    asyncio.run(read("a"))
    serve_page(fake_cms, 2617, 70, "edited")
    asyncio.run(read("b"))
    asyncio.run(read("a"))

    assert [v.diff is None for v in history.versions["a", 2617, 70]] == [True, False]
    assert [v.diff is None for v in history.versions["b", 2617, 70]] == [True]


def test_without_a_history_store_the_output_is_unchanged(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)

    body = text(call(dev_server(fake_cms), "get_announcements", course=2617))

    assert body.startswith(HEADING + "### Course announcements\n")


class BrokenHistory:
    def record(
        self, user_id: str, course_id: int, season_id: int, markdown: str
    ) -> bool:
        raise OperationalError("INSERT", None, ConnectionError())

    def take_changes(
        self, user_id: str, course_id: int, season_id: int
    ) -> SinceLastLooked | None:
        raise OperationalError("SELECT", None, ConnectionError())


def test_a_database_failure_only_drops_the_change_note(fake_cms: FakeCms) -> None:
    serve_courses(fake_cms)

    result = call(
        dev_server(fake_cms, history=BrokenHistory()),
        "get_announcements",
        course=2617,
    )

    assert not result.is_error
    assert text(result).startswith(HEADING + "### Course announcements\n")
