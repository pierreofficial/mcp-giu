"""Notification messages, grouping, quiet hours and cadences (T117, P13 R16-R19)."""

from datetime import UTC, datetime, time, timedelta
from random import Random
from typing import Any, cast

import pytest

from giu_cms_mcp.notify.checks import News, group_grades, group_messages
from giu_cms_mcp.notify.messages import (
    GRADE_VALUES_HINT,
    MAX_GRADE_VALUE_CHARS,
    MAX_MESSAGE_CHARS,
    MAX_SLOT_CHARS,
    Line,
    Template,
    _templates,
    course_title,
    grades_summary,
    rearm_summary,
    render,
    summary,
    with_grade_value,
)
from giu_cms_mcp.notify.round import QUIET_TZ, RoundContext, next_due, quiet_until
from giu_cms_mcp.notify.settings import (
    DEFAULT_CADENCES,
)
from giu_cms_mcp.notify.telegram import Entities, TextEntity, utf16_len
from giu_cms_mcp.store.notifications import Category, RunResult

CMS_CONTENT = Category.CMS_CONTENT
EXAM_SEATS = Category.EXAM_SEATS
TRANSCRIPT = Category.TRANSCRIPT


def test_render_fills_every_slot_and_cuts_long_values() -> None:
    text = render("new_item", course="Math\n 101", item="x" * 500)
    assert text.startswith("📢 New in Math 101: ")
    assert len(text) < 40 + MAX_SLOT_CHARS and text.endswith("…")
    with pytest.raises(ValueError):
        render("new_item", course="Math")
    with pytest.raises(ValueError):
        render("new_item", course="Math", item="Quiz", grade="A")


def test_a_template_slot_that_could_carry_a_grade_is_refused() -> None:
    with pytest.raises(ValueError):
        _templates(Template("bad", "Your {final_grade} is out"))
    # The opt-in values (T136) don't go through a template slot either.
    with pytest.raises(ValueError):
        render("course_grade_new", course="Math", item="Quiz", value="8/10")


def spoilers(text: str, entities: Entities) -> list[str]:
    units = text.encode("utf-16-le")
    return [
        units[2 * e.offset : 2 * (e.offset + e.length)].decode("utf-16-le")
        for e in entities
    ]


ML = "Machine Learning (ICS504)"
SE = "Software Project I (ICS501)"


@pytest.mark.parametrize(
    ("name", "code", "title"),
    [
        ("Machine Learning", "ICS504", ML),
        ("Machine Learning", "", "Machine Learning"),
        ("", "CSEN 401", "CSEN 401"),
        ("", "", "a course"),
    ],
)
def test_course_title(name: str, code: str, title: str) -> None:
    assert course_title(name, code) == title


def test_a_long_course_name_keeps_its_code() -> None:
    title = course_title("Very " * 40, "CSEN 401")
    assert len(title) <= MAX_SLOT_CHARS
    assert title.endswith("… (CSEN 401)")


def test_a_grade_value_is_a_spoiler_after_the_item_name() -> None:
    message = render("course_grade_new", course=ML, item="Quiz 3")
    text, entities = with_grade_value(message, "Quiz 3", " 8 /\n 10 ")
    assert text == f"📝 New grade\n📚 {ML}\n✏️ Quiz 3: 8 / 10"
    # 📝 and 📚 are two UTF-16 code units each: Telegram counts offsets in those.
    assert entities == (TextEntity("spoiler", len(text) + 2 - 6, 6),)
    assert spoilers(text, entities) == ["8 / 10"]
    # With no value, the message alone.
    assert with_grade_value(message, "Quiz 3", None) == (message, ())
    assert with_grade_value(message, "Quiz 3", "  ") == (message, ())
    _, [cut] = with_grade_value(message, "Quiz 3", "9" * 100)
    assert cut.length == MAX_GRADE_VALUE_CHARS


def test_a_grade_with_no_item_line_gets_one_for_its_value() -> None:
    midterm = render("midterm_out", course=ML)
    text, entities = with_grade_value(midterm, "Midterm", "93%")
    assert text == f"📝 Midterm grade is out\n📚 {ML}\n✏️ Midterm: 93%"
    assert spoilers(text, entities) == ["93%"]
    unnamed = render("course_grade_out", course=ML)
    text, entities = with_grade_value(unnamed, "Grade", "8/10")
    assert text == f"📝 New grade\n📚 {ML}\n✏️ Grade: 8/10"
    assert spoilers(text, entities) == ["8/10"]


GRADE_LINES = [
    Line(ML, "Quiz 3", "8 / 10"),
    Line(SE, "Milestone 1 😀", "17 / 20"),
    Line(ML, "Assignment 2", "9 / 10"),
]


def test_a_grades_summary_lists_each_course_and_hides_each_value() -> None:
    text, entities = grades_summary(GRADE_LINES, show_values=True)
    assert text == (
        "📝 3 new grades\n\n"
        f"📚 {ML}\n• Quiz 3: 8 / 10\n• Assignment 2: 9 / 10\n\n"
        f"📚 {SE}\n• Milestone 1 😀: 17 / 20"
    )
    assert spoilers(text, entities) == ["8 / 10", "9 / 10", "17 / 20"]
    assert entities[-1].offset + entities[-1].length == utf16_len(text)


def test_a_grades_summary_without_values_ends_with_the_hint() -> None:
    text, entities = grades_summary(GRADE_LINES, show_values=False)
    assert text == (
        "📝 3 new grades\n\n"
        f"📚 {ML}\n• Quiz 3\n• Assignment 2\n\n"
        f"📚 {SE}\n• Milestone 1 😀\n\n"
        f"{GRADE_VALUES_HINT}"
    )
    assert entities == ()


@pytest.mark.parametrize("show_values", [True, False])
@pytest.mark.parametrize("width", range(40, 60))
def test_a_long_grades_summary_never_cuts_a_line(show_values: bool, width: int) -> None:
    # Different widths put the limit at every place in a line, spoilers included.
    lines = [
        Line(f"Course 😀 {n // 7} {'M' * width}", f"Quiz {n}", "17.25 / 20")
        for n in range(200)
    ]
    text, entities = grades_summary(lines, show_values=show_values)
    assert len(text) <= MAX_MESSAGE_CHARS
    shown = text.count("\n• ")
    assert 6 < shown < 200
    end = "" if show_values else f"\n\n{GRADE_VALUES_HINT}"
    assert text.endswith(
        f"\n…and {200 - shown} more. Ask your AI app for all your grades.{end}"
    )
    assert spoilers(text, entities) == ["17.25 / 20"] * (shown if show_values else 0)
    value = ": 17.25 / 20" if show_values else ""
    assert [line for line in text.splitlines() if line.startswith("•")] == [
        f"• Quiz {n}{value}" for n in range(shown)
    ]


def grade_news(n: int) -> list[News]:
    return [
        News(
            bytes([i]),
            b"f",
            bytes([i]) * 2,
            render("course_grade_new", course=f"Course {i % 2}", item=f"Q{i}"),
            f"Course {i % 2}",
            value=f"{i}/10",
            label=f"New grade: Q{i}",
            value_name=f"Q{i}",
        )
        for i in range(n)
    ]


def test_grade_messages_hint_at_grades_on_unless_values_are_shown() -> None:
    off = group_grades(grade_news(2), show_values=False)
    assert [o.text for o in off] == [
        f"📝 New grade\n📚 Course {i % 2}\n✏️ Q{i}\n\n{GRADE_VALUES_HINT}"
        for i in range(2)
    ]
    assert all(o.entities == () for o in off)
    [summary_off] = group_grades(grade_news(6), show_values=False)
    assert summary_off.text.startswith("📝 6 new grades\n\n📚 Course 0\n• Q0\n• Q2\n")
    assert summary_off.text.endswith(f"\n\n{GRADE_VALUES_HINT}")
    assert "/10" not in summary_off.text and summary_off.entities == ()

    on = group_grades(grade_news(2), show_values=True)
    assert [spoilers(o.text, o.entities) for o in on] == [["0/10"], ["1/10"]]
    assert all(GRADE_VALUES_HINT not in o.text for o in on)
    [summary_on] = group_grades(grade_news(6), show_values=True)
    assert len(summary_on.news) == 6
    assert spoilers(summary_on.text, summary_on.entities) == [
        f"{i}/10" for i in (0, 2, 4, 1, 3, 5)
    ]


def test_a_summary_lists_the_items_under_their_courses() -> None:
    lines = [
        Line(ML, "New content: Lab 6"),
        Line(SE, "New content: Project guidelines"),
        Line(ML, "New announcement: Quiz 3 date"),
    ]
    assert summary(lines) == (
        "📢 3 new items\n\n"
        f"📚 {ML}\n• New content: Lab 6\n• New announcement: Quiz 3 date\n\n"
        f"📚 {SE}\n• New content: Project guidelines"
    )


def test_a_long_summary_counts_what_does_not_fit() -> None:
    text = summary([Line(ML, f"New content: {'x' * 60} {n}") for n in range(40)])
    assert len(text) <= MAX_MESSAGE_CHARS
    shown = text.count("\n• ")
    assert 6 < shown < 40
    assert text.endswith(f"\n…and {40 - shown} more. Ask your AI app for the rest.")


def test_the_rearm_summary_mixes_categories_and_never_shows_a_grade() -> None:
    lines = [
        Line(ML, "New grade: Quiz 3", "8 / 10"),
        Line("", "Your transcript was updated"),
        Line("Machine Learning", "Exam seat: Final"),
    ]
    assert rearm_summary(lines) == (
        "📢 While notifications were stopped: 3 updates\n\n"
        "• Your transcript was updated\n\n"
        f"📚 {ML}\n• New grade: Quiz 3\n\n"
        "📚 Machine Learning\n• Exam seat: Final"
    )


def news(n: int) -> list[News]:
    return [
        News(bytes([i]), b"f", bytes([i]) * 2, f"item {i}", f"Course {i % 2}")
        for i in range(n)
    ]


def test_five_items_go_one_by_one_and_six_as_one_summary() -> None:
    five = group_messages(news(5))
    assert [message.text for message in five] == [f"item {i}" for i in range(5)]
    [one] = group_messages(news(6))
    assert one.text == (
        "📢 6 new items\n\n📚 Course 0\n• item 0\n• item 2\n• item 4\n\n"
        "📚 Course 1\n• item 1\n• item 3\n• item 5"
    )
    assert len(one.news) == 6


def cairo(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=QUIET_TZ)


@pytest.mark.parametrize(
    ("now", "start", "end", "expected"),
    [
        # Over midnight, 23:00-07:00.
        (cairo(10, 23, 30), time(23), time(7), cairo(11, 7)),
        (cairo(11, 2), time(23), time(7), cairo(11, 7)),
        (cairo(11, 7), time(23), time(7), None),
        (cairo(11, 22, 59), time(23), time(7), None),
        # Within one day, 13:00-15:00.
        (cairo(11, 13), time(13), time(15), cairo(11, 15)),
        (cairo(11, 15), time(13), time(15), None),
        # No window.
        (cairo(11, 2), time(5), time(5), None),
        (cairo(11, 2), None, None, None),
    ],
)
def test_quiet_until(
    now: datetime, start: time | None, end: time | None, expected: datetime | None
) -> None:
    assert quiet_until(now.astimezone(UTC), start, end) == expected


def context(**overrides: Any) -> RoundContext:
    fields: dict[str, Any] = {
        "engine": None,
        "hasher": None,
        "unwrapper": None,
        "queue": None,
        "checks": {},
        "cadences": DEFAULT_CADENCES,
        "fast_quiet": timedelta(days=3),
        "cms_client": None,
        "portal_client": None,
        "rng": Random(1),
        **overrides,
    }
    return RoundContext(**cast(Any, fields))


NOW = datetime(2026, 3, 11, 12, tzinfo=UTC)


def between(due: datetime, interval: timedelta) -> bool:
    return NOW + interval * 0.9 <= due <= NOW + interval * 1.1


def test_cadences_with_jitter() -> None:
    ctx = context()
    assert between(
        next_due(ctx, CMS_CONTENT, NOW, {}, RunResult.OK), timedelta(minutes=15)
    )
    assert between(next_due(ctx, EXAM_SEATS, NOW, {}, RunResult.OK), timedelta(hours=1))
    dues = {next_due(ctx, CMS_CONTENT, NOW, {}, RunResult.OK) for _ in range(20)}
    assert len(dues) == 20


def test_the_fast_cadence_holds_for_three_quiet_days() -> None:
    ctx = context()
    recent: dict[str, datetime] = {EXAM_SEATS: NOW - timedelta(days=2, hours=23)}
    old: dict[str, datetime] = {EXAM_SEATS: NOW - timedelta(days=3)}
    assert between(
        next_due(ctx, EXAM_SEATS, NOW, recent, RunResult.OK), timedelta(minutes=15)
    )
    assert between(
        next_due(ctx, EXAM_SEATS, NOW, old, RunResult.OK), timedelta(hours=1)
    )
    # A category without a fast cadence ignores the mark.
    assert between(
        next_due(ctx, CMS_CONTENT, NOW, {CMS_CONTENT: NOW}, RunResult.OK),
        timedelta(minutes=15),
    )
    assert between(
        next_due(ctx, TRANSCRIPT, NOW, {TRANSCRIPT: NOW}, RunResult.OK),
        timedelta(hours=2),
    )


def test_a_rate_limited_check_comes_back_within_15_minutes() -> None:
    ctx = context()
    due = next_due(ctx, TRANSCRIPT, NOW, {}, RunResult.RATE_LIMITED)
    assert between(due, timedelta(minutes=15))
