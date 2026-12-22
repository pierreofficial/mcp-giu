"""Notification messages, grouping, quiet hours and cadences (T117, P13 R16-R19)."""

from datetime import UTC, datetime, time, timedelta
from random import Random
from typing import Any, cast

import pytest

from giu_cms_mcp.notify.checks import News, group_messages
from giu_cms_mcp.notify.messages import (
    MAX_SLOT_CHARS,
    Template,
    _templates,
    render,
    summary,
)
from giu_cms_mcp.notify.round import QUIET_TZ, RoundContext, next_due, quiet_until
from giu_cms_mcp.notify.settings import (
    DEFAULT_CADENCES,
)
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
