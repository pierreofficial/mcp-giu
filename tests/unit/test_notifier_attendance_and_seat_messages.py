"""The attendance-warning and exam-seat checks' items and messages (T120, P13 R11
and R12), from the T091 and T092 fixtures."""

from dataclasses import replace
from datetime import date
from pathlib import Path

from giu_cms_mcp.notify.attendance_and_seats import (
    ExamSeatsCheck,
    course_name,
    seat_block,
    seat_items,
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
    level_3 = "At level 3 the course is dropped. Check with your faculty."
    assert [item.message for item in items] == [
        f"⚠️ Attendance warning: level 1\n📚 Fake Course One (FAKE 101)\n\n{level_3}",
        f"⚠️ Attendance warning: level 2\n📚 Fake Lab & Studio (FAKE 202)\n\n{level_3}",
        "⛔ Attendance warning: level 3\n📚 Fake Course Three (FAKE 303)\n\n"
        + "This means the course is dropped. Check with your faculty.",
    ]
    assert all(item.seen == () for item in items)
    assert items[1].label == "Attendance warning: level 2"


def test_a_warning_without_a_code_is_named_by_its_course() -> None:
    item = warning_item(AttendanceWarning("Winter 2026", "", "Fake Course", 1))
    assert item.course == "Fake Course"
    assert item.message.startswith("⚠️ Attendance warning: level 1\n📚 Fake Course\n")


def test_no_warnings_is_no_items() -> None:
    assert parse_attendance_warnings(fixture("attendance/none.html")) == []


# Exam seats (R12)


def test_each_exam_is_a_block_with_date_time_hall_and_seat() -> None:
    items = seat_items(parse_exam_seats(fixture("exam_seats/several.html")))

    assert [item.message for item in items] == [
        f"📚 Example Mathematics\n{MATHS_FACTS}",
        "📚 Example Programming\n📝 Midterm\n📅 Mon 21 Dec, 15:00\n"
        + "📍 Exam Hall 3, seat 42",
        "📚 Example Networks\n📝 Final\n📅 Wed 23 Dec, 12:30\n📍 Hall B1, seat 17",
        "📚 Example German & Writing\n📝 Makeup\n📅 Tue 5 Jan, 11:15\n"
        + "📍 Lab C7.02, seat 5",
    ]
    assert items[2].label == "Exam seat: Final"
    assert items[2].key == ("Example Networks - Winter 2026", "Final", "0")
    assert items[2].seen == ("23/12/2026", "12:30 PM", "Hall B1", "17")
    assert items[2].course == "Example Networks"


def test_a_block_shows_what_the_page_gave_when_it_cannot_be_read() -> None:
    unread = replace(
        NETWORKS, date_text="TBA", iso_date=None, start="soon", hall="B3", seat=""
    )
    assert seat_block(unread) == (
        "📚 Example Networks\n📝 Final\n📅 TBA, soon\n📍 hall B3, seat not given"
    )


def test_a_second_exam_of_the_same_course_and_type_has_its_own_key() -> None:
    items = seat_items([NETWORKS, replace(NETWORKS, date_text="30/12/2026", seat="3")])
    assert [item.key[2] for item in items] == ["0", "1"]


def test_the_season_is_cut_from_the_course_cell() -> None:
    assert course_name("Example Networks - Winter 2026") == "Example Networks"
    assert course_name("Data - Structures - Spring 2027") == "Data - Structures"
    assert course_name("Example Networks") == "Example Networks"


NETWORKS_FACTS = "📝 Final\n📅 Wed 23 Dec, 12:30\n📍 Hall B1, seat 17"
MATHS_FACTS = "📝 Final\n📅 Mon 21 Dec, 09:00\n📍 Exam Hall 1, seat 108"


def test_new_and_changed_exams_go_as_one_message() -> None:
    found = [
        news(f"📚 Example Networks\n{NETWORKS_FACTS}"),
        news(f"📚 Example Mathematics\n{MATHS_FACTS}", changed=True),
    ]

    [outgoing] = ExamSeatsCheck().group(found)

    assert outgoing.text == (
        f"🪑 Exam seats\n\n📚 Example Networks\n{NETWORKS_FACTS}\n\n"
        f"📚 Example Mathematics (changed)\n{MATHS_FACTS}"
    )
    assert outgoing.news == tuple(found)
    assert ExamSeatsCheck().group([]) == []


def test_one_exam_says_in_its_first_line_whether_it_changed() -> None:
    block = seat_block(NETWORKS)
    [new] = ExamSeatsCheck().group([news(block)])
    assert new.text == f"🪑 Exam seat\n📚 Example Networks\n{NETWORKS_FACTS}"
    [changed] = ExamSeatsCheck().group([news(block, changed=True)])
    assert changed.text == (
        f"🪑 Exam seat changed\n📚 Example Networks\n{NETWORKS_FACTS}"
    )


def test_too_many_exams_for_one_message_end_with_how_many_more() -> None:
    blocks = [(f"📚 Course {n}\n{MATHS_FACTS}", False) for n in range(40)]

    text = exam_seats(blocks)

    assert len(text) <= MAX_MESSAGE_CHARS
    shown = text.count("📚 ")
    assert 5 < shown < 40
    assert text.endswith(
        f"{MATHS_FACTS}\n\n…and {40 - shown} more. "
        "Ask your AI app for all your exam seats."
    )
