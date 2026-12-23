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
    Template,
    _templates,
    grade_values_summary,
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


def test_a_grade_value_is_a_spoiler_after_the_message() -> None:
    message = "📝 CSEN 401: new grade: Quiz 2"
    text, entities = with_grade_value(message, " 8 /\n 10 ")
    assert text == "📝 CSEN 401: new grade: Quiz 2: 8 / 10"
    # The emoji is two UTF-16 code units: Telegram counts offsets in those.
    assert entities == (TextEntity("spoiler", len(message) + 3, 6),)
    assert spoilers(text, entities) == ["8 / 10"]
    assert with_grade_value(message, None) == (message, ())
    assert with_grade_value(message, "  ") == (message, ())
    _, [cut] = with_grade_value(message, "9" * 100)
    assert cut.length == MAX_GRADE_VALUE_CHARS


def test_a_grade_values_summary_hides_each_value() -> None:
    grades = [(f"📝 Math 😀: new grade: Quiz {n}", f"{n}/10") for n in range(6)]
    text, entities = grade_values_summary(grades)
    assert text.splitlines() == ["📝 6 new grades:"] + [
        f"• Math 😀: new grade: Quiz {n}: {n}/10" for n in range(6)
    ]
    assert spoilers(text, entities) == [f"{n}/10" for n in range(6)]
    assert all(e.offset + e.length <= utf16_len(text) for e in entities)


def test_a_long_grade_values_summary_counts_what_does_not_fit() -> None:
    grades = [(f"📝 {'M' * 60}: new grade: Quiz {n}", "8/10") for n in range(200)]
    text, entities = grade_values_summary(grades)
    assert len(text) <= MAX_MESSAGE_CHARS
    shown = text.count("\n• ")
    assert 6 < shown < 200 and len(entities) == shown
    assert text.endswith(
        f"\n…and {200 - shown} more. Ask your AI app for all your grades."
    )
    assert spoilers(text, entities) == ["8/10"] * shown


def grade_news(n: int) -> list[News]:
    return [
        News(
            bytes([i]),
            b"f",
            bytes([i]) * 2,
            f"📝 Course {i % 2}: new grade: Q{i}",
            f"Course {i % 2}",
            value=f"{i}/10",
        )
        for i in range(n)
    ]


def test_grade_messages_hint_at_grades_on_unless_values_are_shown() -> None:
    off = group_grades(grade_news(2), show_values=False)
    assert [o.text for o in off] == [
        f"📝 Course {i % 2}: new grade: Q{i}\n{GRADE_VALUES_HINT}" for i in range(2)
    ]
    assert all(o.entities == () for o in off)
    [summary_off] = group_grades(grade_news(6), show_values=False)
    assert summary_off.text == (
        f"📢 6 new items in 2 courses: Course 0 and Course 1\n{GRADE_VALUES_HINT}"
    )
    assert "/10" not in summary_off.text

    on = group_grades(grade_news(2), show_values=True)
    assert [spoilers(o.text, o.entities) for o in on] == [["0/10"], ["1/10"]]
    assert all(GRADE_VALUES_HINT not in o.text for o in on)
    [summary_on] = group_grades(grade_news(6), show_values=True)
    assert len(summary_on.news) == 6
    assert spoilers(summary_on.text, summary_on.entities) == [
        f"{i}/10" for i in range(6)
    ]


@pytest.mark.parametrize(
    ("courses", "expected"),
    [
        (["Math"] * 6, "📢 6 new items in 1 course: Math"),
        (
            ["Math", "Physics", "Math", "DB", "DB", "Physics"],
            "📢 6 new items in 3 courses: Math, Physics and DB",
        ),
        (
            ["A", "B", "C", "D", "E", "E"],
            "📢 6 new items in 5 courses: A, B, C and 2 more",
        ),
        ([""] * 6, "📢 6 new items in your courses: open GIU to see them"),
    ],
)
def test_summary(courses: list[str], expected: str) -> None:
    assert summary(courses) == expected


def news(n: int) -> list[News]:
    return [
        News(bytes([i]), b"f", bytes([i]) * 2, f"item {i}", f"Course {i % 2}")
        for i in range(n)
    ]


def test_five_items_go_one_by_one_and_six_as_one_summary() -> None:
    five = group_messages(news(5))
    assert [message.text for message in five] == [f"item {i}" for i in range(5)]
    [one] = group_messages(news(6))
    assert one.text == "📢 6 new items in 2 courses: Course 0 and Course 1"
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
