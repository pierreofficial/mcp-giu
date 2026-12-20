"""`search` (T044) without a database: its arguments, the reply when there is no index,
and how each kind of hit is shown and opened."""

import pytest
from fake_cms import FakeCms
from file_reading import serve
from tool_harness import MemorySearch, call, dev_server
from tool_harness import text as result_text

from giu_cms_mcp.store.search import (
    HIT_END,
    HIT_START,
    SearchCoverage,
    SearchDoc,
    SearchHit,
    SearchResults,
)
from giu_cms_mcp.tools.search import format_results, snippet_markdown

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

COVERAGE = SearchCoverage(course_pages=0, course_codes=[], notifications=1, files=0)


def hit_lines(hit: SearchHit) -> list[str]:
    output = format_results("x", SearchResults([hit], 1, COVERAGE))
    return output.split("\n\n")[2:-1]


def test_without_a_database_search_is_unsupported(fake_cms: FakeCms) -> None:
    result = call(dev_server(fake_cms), "search", query="lab")

    assert result.is_error
    assert "**Error `unsupported`:** Search is not available" in result_text(result)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"query": " \n "}, "query must be words"),
        ({"query": "word " * 101}, "query is too long"),
        ({"query": "lab", "offset": -1}, "offset must be a whole number"),
    ],
)
def test_bad_arguments_are_refused_before_searching(
    fake_cms: FakeCms, arguments: dict[str, object], message: str
) -> None:
    index = MemorySearch()

    result = call(dev_server(fake_cms, search_index=index), "search", **arguments)

    assert result.is_error
    assert message in result_text(result)
    assert index.searches == []


def test_the_query_is_searched_for_the_user_with_spaces_collapsed(
    fake_cms: FakeCms,
) -> None:
    serve(fake_cms, {})
    index = MemorySearch()
    user = "dev"
    index.add(user, [SearchDoc("notification:9", "notification", "Room change", "")])

    result = call(
        dev_server(fake_cms, search_index=index),
        "search",
        query="  room\n change ",
        course=2617,
        offset=0,
    )

    assert index.searches == [(user, "room change", 2617, 0)]
    assert "## Search results for `room change`" in result_text(result)
    assert "No results in this course." in result_text(result)


def test_a_notification_hit_opens_with_get_notification() -> None:
    hit = SearchHit(
        kind="notification",
        title="Room change",
        snippet=f"Moved to {HIT_START}Hall{HIT_END} B",
        posted_at="2026-11-30T10:00:00+01:00",
        notification_id=9,
    )

    assert hit_lines(hit) == [
        "### 1. Room change",
        (
            "Notification \N{MIDDLE DOT} Posted 2026-11-30 \N{MIDDLE DOT} "
            "`notificationId: 9`"
        ),
        "> Moved to **Hall** B",
        "Open: `get_notification(id=9)`",
    ]


def test_a_slide_inside_a_zip_opens_that_slide() -> None:
    hit = SearchHit(
        kind="file",
        title="Week 3 material",
        snippet="",
        course_id=2617,
        season_id=70,
        content_id=5003,
        file_name="GIU_2617_70_9002.zip",
        inner_path="slides/intro.pptx",
        page=4,
        slides=True,
        has_file=True,
    )

    assert hit_lines(hit) == [
        "### 1. Week 3 material",
        (
            "Slide 4 of `GIU_2617_70_9002.zip` \N{MIDDLE DOT} "
            '`inner_path: "slides/intro.pptx"` \N{MIDDLE DOT} '
            "`courseId: 2617`, `seasonId: 70` \N{MIDDLE DOT} `contentId: 5003`"
        ),
        (
            "Open: `read_file(course=2617, season=70, contentId=5003, "
            'inner_path="slides/intro.pptx", slides=4)`'
        ),
    ]


def test_a_course_announcement_opens_with_get_announcements() -> None:
    hit = SearchHit(
        kind="announcement",
        title="Course announcements",
        snippet="",
        course_id=2617,
        season_id=70,
    )

    assert hit_lines(hit)[-1] == ("Open: `get_announcements(course=2617, season=70)`")


def test_a_snippet_is_escaped_and_its_matches_bolded() -> None:
    snippet = (
        f"# {HIT_START}Lab{HIT_END} {HIT_START}5{HIT_END}:\n"
        f"*not* bold, [link](x) and {HIT_START}lab{HIT_END}s"
    )

    assert snippet_markdown(snippet) == (
        r"\# **Lab 5**: \*not\* bold, \[link\](x) and **lab**s"
    )


def test_a_snippet_starting_like_a_list_stays_a_line_of_text() -> None:
    assert snippet_markdown("- one") == r"\- one"
    assert snippet_markdown("1. one") == r"1\. one"
    assert snippet_markdown("") == ""
