from datetime import date
from pathlib import Path

import pytest

from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.exam_seats import (
    ExamSeat,
    parse_date,
    parse_exam_seats,
    start_minutes,
)

FIXTURES = Path(__file__).parents[2] / "fixtures" / "portal" / "exam_seats"


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def test_several_exams_are_sorted_by_date_then_start_time() -> None:
    seats = parse_exam_seats(fixture("several"))

    assert seats == [
        ExamSeat(
            course="Example Mathematics - Winter 2026",
            day="Monday",
            date_text="21/12/2026",
            iso_date=date(2026, 12, 21),
            start="9:00 AM",
            end="11:00 AM",
            hall="Exam Hall 1",
            seat="108",
            exam_type="Final",
        ),
        ExamSeat(
            course="Example Programming - Winter 2026",
            day="Monday",
            date_text="21/12/2026",
            iso_date=date(2026, 12, 21),
            start="3:00 PM",
            end="5:00 PM",
            hall="Exam Hall 3",
            seat="42",
            exam_type="Midterm",
        ),
        ExamSeat(
            course="Example Networks - Winter 2026",
            day="Wednesday",
            date_text="23/12/2026",
            iso_date=date(2026, 12, 23),
            start="12:30 PM",
            end="2:30 PM",
            hall="Hall B1",
            seat="17",
            exam_type="Final",
        ),
        ExamSeat(
            course="Example German & Writing - Winter 2026",
            day="Tuesday",
            date_text="05/01/2027",
            iso_date=date(2027, 1, 5),
            start="11:15 AM",
            end="12:45 PM",
            hall="Lab C7.02",
            seat="5",
            exam_type="Makeup",
        ),
    ]


def test_a_header_only_table_is_no_seats() -> None:
    assert parse_exam_seats(fixture("empty")) == []


def test_a_missing_table_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged):
        parse_exam_seats(fixture("layout_changed"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("<td>Hall</td>", "<td>Room</td>"),
        ("<td>Seat</td>", ""),
        ("<td>Exam Type</td>", "<td>Exam Type</td><td>Exam Type</td>"),
        ("<td>Lab C7.02</td>", ""),
    ],
    ids=["renamed column", "missing column", "repeated column", "short row"],
)
def test_a_changed_table_is_a_layout_change(old: str, new: str) -> None:
    html = fixture("several")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_exam_seats(html.replace(old, new))


def test_start_and_end_headers_are_accepted() -> None:
    html = (
        fixture("several")
        .replace("<td>Start Time</td>", "<td>Start</td>")
        .replace("<td>End Time</td>", "<td>End</td>")
    )

    assert [seat.start for seat in parse_exam_seats(html)][:2] == [
        "9:00 AM",
        "3:00 PM",
    ]


def test_blank_rows_are_skipped() -> None:
    html = fixture("empty").replace(
        "</table>\n        </td>", "<tr><td>&nbsp;</td></tr></table>\n        </td>", 1
    )
    assert "&nbsp;" in html

    assert parse_exam_seats(html) == []


def test_a_date_that_does_not_parse_keeps_its_text_and_goes_last() -> None:
    html = fixture("several").replace("<td>23/12/2026</td>", "<td>To be announced</td>")

    seats = parse_exam_seats(html)

    assert seats[-1].date_text == "To be announced"
    assert seats[-1].iso_date is None
    assert seats[-1].course == "Example Networks - Winter 2026"


@pytest.mark.parametrize(
    ("text", "day", "expected"),
    [
        ("21/12/2026", "Monday", date(2026, 12, 21)),
        ("12/21/2026", "", date(2026, 12, 21)),
        ("2026-12-21", "", date(2026, 12, 21)),
        ("21-12-2026", "Mon", date(2026, 12, 21)),
        ("21 Dec 2026", "", date(2026, 12, 21)),
        ("Monday, December 21, 2026", "", date(2026, 12, 21)),
        ("05/01/2027", "Tuesday", date(2027, 1, 5)),
        ("05/01/2027", "Saturday", date(2027, 5, 1)),
        ("05/01/2027", "", None),
        ("05/01/2027", "Day 1", None),
        ("21/12/2026", "Friday", None),
        ("31/02/2026", "", None),
        ("TBA", "", None),
        ("", "", None),
    ],
)
def test_parse_date(text: str, day: str, expected: date | None) -> None:
    assert parse_date(text, day) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("9:00 AM", 9 * 60),
        ("12:30 PM", 12 * 60 + 30),
        ("12:15 AM", 15),
        ("09:00", 9 * 60),
        ("13:30:00", 13 * 60 + 30),
        ("1:00 p.m.", 13 * 60),
        ("13:00 PM", None),
        ("25:00", None),
        ("noon", None),
    ],
)
def test_start_minutes(text: str, expected: int | None) -> None:
    assert start_minutes(text) == expected
