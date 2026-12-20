import asyncio
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH, Season
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.tools.course_arg import (
    ResolvedCourse,
    SeasonArgument,
    match_course,
    resolve_course,
)
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms"
HTML = {"Content-Type": "text/html; charset=utf-8"}
SEE_COURSES = (
    'Call `list_courses(season="all")` to see your courses in every season with '
    "their courseId and seasonId."
)


def season(
    season_id: int, title: str, *courses: Course, current: bool = False
) -> Season:
    return Season(season_id, title, current, courses)


def course(
    code: str, name: str, course_id: int, season_id: int, status: str = "Active"
) -> Course:
    return Course(code, name, course_id, season_id, status)


# Not in seasonId order, like the CMS page.
SEASONS = [
    season(
        65,
        "Spring 2026",
        course("CSEN 301", "Example Data Structures", 2501, 65),
        course("CHEM 101", "Example Chemistry", 2503, 65, "Canceled"),
        course("ENGL 101", "Example Writing (Group A)", 2510, 65),
        course("ENGL 101", "Example Writing (Group B)", 2511, 65),
    ),
    season(
        70,
        "Winter 2026",
        course("CSEN 401", "Example Programming Lab", 2617, 70),
        course("MATH 101", "Example Mathematics", 2618, 70),
        course("PHYS 101", "Example Physics", 2620, 70, "Canceled"),
        current=True,
    ),
    season(
        60,
        "Winter 2025",
        course("CSEN 301", "Example Data Structures", 2501, 60),
        course("CSEN 101", "Example Introduction", 2401, 60),
        course("PHYS 101", "Example Physics", 2420, 60),
    ),
]


def error(course_arg: str | int, season_arg: SeasonArgument = None) -> str:
    with pytest.raises(ToolError) as raised:
        match_course(SEASONS, course_arg, season_arg)
    return str(raised.value)


def ids(resolved: ResolvedCourse) -> tuple[int, int]:
    return resolved.course.course_id, resolved.season.season_id


@pytest.mark.parametrize(
    "argument",
    [
        2617,
        "2617",
        " 2617 ",
        "CSEN 401",
        "csen401",
        "CSEN-401",
        " csen   401 ",
        "programming lab",
        "PROGRAMMING",
        "Lab",
        "401",
        "CSEN 401 \N{EN DASH} Example Programming Lab",
        "ｃｓｅｎ ４０１",  # full-width, NFKC-normalised
    ],
)
def test_id_code_and_partial_name_resolve_to_the_same_course(
    argument: str | int,
) -> None:
    resolved = match_course(SEASONS, argument)

    assert ids(resolved) == (2617, 70)
    assert resolved.course.code == "CSEN 401"
    assert resolved.season.title == "Winter 2026"
    # The current season, and the only one with the course: nothing to say.
    assert resolved.note is None


def test_an_id_match_wins_over_a_name_match() -> None:
    by_id = SEASONS + [
        season(55, "Old", course("ABCD 100", "Course 2618 Notes", 1, 55))
    ]

    assert ids(match_course(by_id, "2618")) == (2618, 70)


def test_a_whole_name_wins_over_a_longer_name_that_contains_it() -> None:
    both = [
        season(
            70,
            "Winter 2026",
            course("MATH 101", "Mathematics I", 2701, 70),
            course("MATH 102", "Mathematics II", 2702, 70),
            current=True,
        )
    ]

    assert ids(match_course(both, "mathematics i")) == (2701, 70)
    assert ids(match_course(both, "Mathematics  II")) == (2702, 70)
    with pytest.raises(ToolError, match="`mathematics` matches 2 courses"):
        match_course(both, "mathematics")


def test_no_match_is_not_found_with_a_hint() -> None:
    assert error("Networks") == (
        f"**Error `not_found`:** No course matches `Networks`. {SEE_COURSES}"
    )
    assert error(9999).startswith("**Error `not_found`:** No course matches `9999`.")
    assert error("Data Structures", "current") == (
        "**Error `not_found`:** No course matches `Data Structures` in season 70. "
        f"{SEE_COURSES}"
    )


def test_several_courses_are_ambiguous_and_none_is_picked() -> None:
    message = error("example")

    assert message == (
        "**Error `ambiguous`:** `example` matches 8 courses, so none was picked. "
        "Ask which one is meant, then call again with its courseId as course and "
        "its seasonId as season:\n"
        "\n"
        "| Code | Name | courseId | seasonId |\n"
        "|---|---|---|---|\n"
        "| CSEN 401 | Example Programming Lab | 2617 | 70 |\n"
        "| MATH 101 | Example Mathematics | 2618 | 70 |\n"
        "| CSEN 301 | Example Data Structures | 2501 | 65 |\n"
        "| ENGL 101 | Example Writing (Group A) | 2510 | 65 |\n"
        "| ENGL 101 | Example Writing (Group B) | 2511 | 65 |\n"
        "| CSEN 101 | Example Introduction | 2401 | 60 |\n"
        "| CSEN 301 | Example Data Structures | 2501 | 60 |\n"
        "| PHYS 101 | Example Physics | 2420 | 60 |"
    )


def test_a_partial_code_shared_by_several_courses_is_ambiguous() -> None:
    message = error("csen")

    assert message.startswith("**Error `ambiguous`:** `csen` matches 4 courses")
    for row in ("| 2617 | 70 |", "| 2501 | 65 |", "| 2501 | 60 |", "| 2401 | 60 |"):
        assert row in message


def test_one_code_with_two_ids_in_one_season_is_ambiguous() -> None:
    message = error("ENGL 101")

    assert message.startswith("**Error `ambiguous`:** `ENGL 101` matches 2 courses")
    assert "| 2510 | 65 |" in message and "| 2511 | 65 |" in message


def test_a_course_in_several_seasons_resolves_to_the_latest_and_says_so() -> None:
    for argument in ("CSEN 301", "data structures", 2501):
        resolved = match_course(SEASONS, argument)

        assert ids(resolved) == (2501, 65)
        assert resolved.note == (
            "_No season given: showing Spring 2026 (`seasonId: 65`), the latest "
            "season with this course. Also in: `seasonId: 60`._"
        )


def test_a_course_only_in_a_previous_season_says_which_season() -> None:
    resolved = match_course(SEASONS, "introduction")

    assert ids(resolved) == (2401, 60)
    assert resolved.note == (
        "_No season given: showing Winter 2025 (`seasonId: 60`), the latest "
        "season with this course._"
    )


@pytest.mark.parametrize("season_arg", [60, "60", " 60 "])
def test_a_given_season_is_used_without_a_note(season_arg: SeasonArgument) -> None:
    resolved = match_course(SEASONS, "data structures", season_arg)

    assert ids(resolved) == (2501, 60)
    assert resolved.note is None


def test_season_current_is_the_season_the_cms_marks_current() -> None:
    resolved = match_course(SEASONS, "mathematics", " Current ")

    assert ids(resolved) == (2618, 70)
    assert resolved.note is None


def test_a_dropped_course_is_skipped_for_an_earlier_active_one() -> None:
    resolved = match_course(SEASONS, "physics")

    assert ids(resolved) == (2420, 60)
    assert resolved.note is not None and "Winter 2025" in resolved.note
    # The dropped season isn't offered as an alternative.
    assert "Also in" not in resolved.note


def test_only_dropped_matches_are_not_found() -> None:
    assert error("chemistry") == (
        "**Error `not_found`:** `chemistry` matches only courses you dropped, and "
        f"the CMS doesn't open a dropped course. {SEE_COURSES}"
    )
    assert error("physics", 70).startswith(
        "**Error `not_found`:** `physics` matches only courses you dropped in season 70,"
    )


def test_an_unknown_season_is_not_found() -> None:
    assert error("CSEN 401", 99) == (
        f"**Error `not_found`:** You have no courses in season 99. {SEE_COURSES}"
    )
    no_current = [season(60, "Winter 2025", course("CSEN 101", "Intro", 2401, 60))]
    with pytest.raises(ToolError, match="doesn't mark any of your seasons as current"):
        match_course(no_current, "CSEN 101", "current")


@pytest.mark.parametrize("argument", ["", "   ", 0, -5, True, "---"])
def test_an_empty_or_invalid_course_argument(argument: str | int) -> None:
    message = error(argument)

    assert message.startswith("**Error `not_found`:**")
    if argument == "---":  # no letters or digits: matches nothing
        assert "No course matches `---`" in message
    else:
        assert "course must be a course code" in message


@pytest.mark.parametrize("season_arg", ["all", "last", "", "-70", "٧٠", 0, -1, True])
def test_an_invalid_season_argument(season_arg: SeasonArgument) -> None:
    message = error("CSEN 401", season_arg)

    assert message.startswith(
        '**Error `not_found`:** season must be "current" or a seasonId'
    )
    assert SEE_COURSES in message


def test_the_argument_is_shown_safely() -> None:
    assert "No course matches ``a`b``." in error("a`b")
    long = error("x" * 200)
    assert "`" + "x" * 59 + "\N{HORIZONTAL ELLIPSIS}`" in long
    assert "x" * 60 not in long


class _Source:
    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        pass


def resolve(
    fake_cms: FakeCms, course_arg: str | int, season_arg: SeasonArgument = None
) -> ResolvedCourse:
    pool = SessionPool(
        _Source(),
        client_factory=lambda c: CmsClient(c.username, c.nt_hash, transport=fake_cms),
    )
    try:
        return asyncio.run(
            resolve_course(UserContext("user-a", pool), course_arg, season_arg)
        )
    finally:
        pool.close()


def pages(fake_cms: FakeCms) -> list[str]:
    return [r.url for r in fake_cms.requests if r.ntlm_message_type is None]


def test_resolve_course_reads_the_all_courses_page_once(fake_cms: FakeCms) -> None:
    body = (FIXTURES / "all_courses" / "normal.html").read_text(encoding="utf-8")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=body, headers=HTML)

    resolved = resolve(fake_cms, "csen301")

    assert ids(resolved) == (2501, 65)
    assert resolved.note == (
        "_No season given: showing Spring 2026 (`seasonId: 65`), the latest "
        "season with this course._"
    )
    assert pages(fake_cms) == [f"https://cms.giu-uni.de{ALL_COURSES_PATH}"]


@pytest.mark.parametrize(
    ("course_arg", "season_arg"), [("", None), ("CSEN 401", "all")]
)
def test_resolve_course_checks_arguments_before_any_request(
    fake_cms: FakeCms, course_arg: str, season_arg: SeasonArgument
) -> None:
    with pytest.raises(ToolError, match="not_found"):
        resolve(fake_cms, course_arg, season_arg)

    assert pages(fake_cms) == []


def test_resolve_course_maps_cms_errors(fake_cms: FakeCms) -> None:
    body = (FIXTURES / "error_page" / "does_not_exist.html").read_text(encoding="utf-8")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=body, headers=HTML)

    with pytest.raises(ToolError) as raised:
        resolve(fake_cms, "CSEN 401")

    assert str(raised.value) == (
        "**Error `not_found`:** The CMS page with all your courses was not found."
    )
