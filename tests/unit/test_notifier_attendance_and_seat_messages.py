"""The attendance-warning and exam-seat checks' items and messages (T120, P13 R11
and R12), from the T091 and T092 fixtures."""

from dataclasses import replace
from datetime import date
from pathlib import Path

from giu_cms_mcp.notify.attendance_and_seats import (
    ExamSeatsCheck,
    course_name,
    seat_items,
    seat_line,
    warning_item,
)
from giu_cms_mcp.notify.checks import News
from giu_cms_mcp.notify.messages import MAX_MESSAGE_CHARS, exam_seats
from giu_cms_mcp.parsers.attendance_warnings import (
    AttendanceWarning,
    parse_attendance_warnings,
)
from giu_cms_mcp.parsers.exam_seats import ExamSeat, parse_exam_seats

FIXTURES = Path(__file__).parents[1] / "fixtures" / "portal"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


NETWORKS = ExamSeat(
    course="Example Networks - Winter 2026",
    day="Wednesday",
    date_text="23/12/2026",
    iso_date=date(2026, 12, 23),
    start="12:30 PM",
    end="2:30 PM",
    hall="Hall B1",
    seat="17",
    exam_type="Final",
)


def news(message: str, *, changed: bool = False) -> News:
    return News(message.encode(), b"", message.encode(), message, "", changed=changed)


# Attendance warnings (R11)


def test_each_warning_is_keyed_by_season_course_and_level() -> None:
    items = [
        warning_item(warning)
        for warning in parse_attendance_warnings(fixture("attendance/levels.html"))
    ]

    assert [item.key for item in items] == [
        ("Winter 2026 FAK-UG-Settings", "FAKE 101", "1"),
        ("Winter 2026 FAK-UG-Settings", "FAKE 202", "2"),
        ("Winter 2026 FAK-UG-Settings", "FAKE 303", "3"),
    ]
    warning = "Level 3 means the course is dropped; check with your faculty."
    assert [item.message for item in items] == [
        f"⚠️ FAKE 101: new attendance warning (level 1). {warning}",
        f"⚠️ FAKE 202: new attendance warning (level 2). {warning}",
        "⚠️ FAKE 303: attendance warning level 3, so the course is dropped. "
        + "Check with your faculty.",
    ]
    assert all(item.seen == () for item in items)


def test_a_warning_without_a_code_is_named_by_its_course() -> None:
    item = warning_item(AttendanceWarning("Winter 2026", "", "Fake Course", 1))
    assert item.course == "Fake Course"
    assert item.message.startswith("⚠️ Fake Course: new attendance warning (level 1)")


def test_no_warnings_is_no_items() -> None:
    assert parse_attendance_warnings(fixture("attendance/none.html")) == []


# Exam seats (R12)


def test_each_exam_is_one_line_with_date_time_hall_and_seat() -> None:
    items = seat_items(parse_exam_seats(fixture("exam_seats/several.html")))

    assert [item.message for item in items] == [
        "Example Mathematics final, Mon 21 Dec, 09:00, Exam Hall 1, seat 108",
        "Example Programming midterm, Mon 21 Dec, 15:00, Exam Hall 3, seat 42",
        "Example Networks final, Wed 23 Dec, 12:30, Hall B1, seat 17",
        "Example German & Writing makeup, Tue 5 Jan, 11:15, Lab C7.02, seat 5",
    ]
    assert items[2].key == ("Example Networks - Winter 2026", "Final", "0")
    assert items[2].seen == ("23/12/2026", "12:30 PM", "Hall B1", "17")
    assert items[2].course == "Example Networks"


def test_a_line_shows_what_the_page_gave_when_it_cannot_be_read() -> None:
    unread = replace(
        NETWORKS, date_text="TBA", iso_date=None, start="soon", hall="B3", seat=""
    )
    line = seat_line(unread)
    assert line == "Example Networks final, TBA, soon, hall B3, seat not given"


def test_a_second_exam_of_the_same_course_and_type_has_its_own_key() -> None:
    items = seat_items([NETWORKS, replace(NETWORKS, date_text="30/12/2026", seat="3")])
    assert [item.key[2] for item in items] == ["0", "1"]


def test_the_season_is_cut_from_the_course_cell() -> None:
    assert course_name("Example Networks - Winter 2026") == "Example Networks"
    assert course_name("Data - Structures - Spring 2027") == "Data - Structures"
    assert course_name("Example Networks") == "Example Networks"


def test_new_and_changed_exams_go_as_one_message() -> None:
    lines = [
        "Example Networks final, Wed 23 Dec, 12:30, Hall B1, seat 17",
        "Example Mathematics final, Mon 21 Dec, 09:00, Exam Hall 1, seat 108",
    ]
    found = [news(lines[0]), news(lines[1], changed=True)]

    [outgoing] = ExamSeatsCheck().group(found)

    assert outgoing.text == (f"🪑 Exam seats:\n• {lines[0]}\n• {lines[1]} (changed)")
    assert outgoing.news == tuple(found)
    assert ExamSeatsCheck().group([]) == []


def test_one_exam_is_one_line() -> None:
    [outgoing] = ExamSeatsCheck().group([news("Networks final, seat 17")])
    assert outgoing.text == "🪑 Exam seats: Networks final, seat 17"


def test_too_many_exams_for_one_message_end_with_how_many_more() -> None:
    lines = [
        f"Course {n} final, Mon 21 Dec, 09:00, Exam Hall 1, seat {n}" for n in range(40)
    ]

    text = exam_seats(lines)

    assert len(text) <= MAX_MESSAGE_CHARS
    shown = text.count("\n• ")
    assert 0 < shown < 40
    assert text.endswith(
        f"\n…and {40 - shown} more. Ask your AI app for all your exam seats."
    )
