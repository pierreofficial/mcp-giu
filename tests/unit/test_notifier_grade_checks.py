"""The grade checks' helpers (T121): cutting values out of names, reading the
transcript lock message and the course-grades slow-down."""

import pytest

from giu_cms_mcp.notify.grade_checks import (
    COURSE_GRADES_SLOW_AFTER,
    SLOW_COURSE_GRADES,
    course_grades_cadence,
    course_name,
    is_grade,
    item_name,
    pending_evaluations,
    without_values,
)
from giu_cms_mcp.notify.settings import DEFAULT_CADENCES
from giu_cms_mcp.store.notifications import Category


@pytest.mark.parametrize(
    ("name", "cut"),
    [
        ("Quiz 3", "Quiz 3"),
        ("Quiz 3 (17.25/20)", "Quiz 3"),
        ("Assignment 2 - 8 / 10", "Assignment 2"),
        ("Project: 93%", "Project"),
        ("Bonus 93 %", "Bonus"),
        ("Quiz 4 [1.37]", "Quiz 4"),
        ("Lab 5 18/", "Lab 5"),
        ("17.25", ""),
    ],
)
def test_without_values_cuts_anything_shaped_like_a_grade(name: str, cut: str) -> None:
    assert without_values(name) == cut


@pytest.mark.parametrize(
    ("label", "name"),
    [
        (
            "GIU-Cairo.Informatics and Computer Science - Data Science 5th - "
            + "ICS501 Software Project I",
            "Software Project I (ICS501)",
        ),
        ("GIU-Cairo.Faculty - Program 3rd - CSEN 401 Lab", "Lab (CSEN 401)"),
        ("MATH 203 - Mathematics III - Fall 2026", "Mathematics III (MATH 203)"),
        ("CSE-40100.Computer Programming Lab", "Computer Programming Lab (CSE-40100)"),
        ("Faculty - Program - ICS501", "ICS501"),
        ("Faculty - Program - ICS501 Project (17.25/20)", "Project (ICS501)"),
        # No code: the last part. A value isn't a code.
        ("Faculty - Program 5th - Software Project", "Software Project"),
        ("Faculty - Quiz CSEN 18/20", "Quiz CSEN"),
        ("Faculty - 93%", "a course"),
    ],
)
def test_course_name_is_the_course_part_of_the_label(label: str, name: str) -> None:
    assert course_name(label) == name


@pytest.mark.parametrize(
    ("cell", "graded"),
    [
        ("/ 40", False),
        (" /40", False),
        ("- / 40", False),
        ("N/A", False),
        ("-", False),
        ("", False),
        ("0 / 20", True),
        ("35 / 40", True),
        ("17.25/20", True),
        ("8.5", True),
        ("93%", True),
        ("A-", True),
    ],
)
def test_only_a_number_before_the_slash_is_a_grade(cell: str, graded: bool) -> None:
    assert is_grade(cell) is graded


@pytest.mark.parametrize(
    ("kind", "element", "name"),
    [
        ("Quiz 3", "Question1", "Quiz 3, Question 1"),
        ("Quiz 3", "Total Grade", "Quiz 3"),
        ("Quiz 3", "Quiz 3", "Quiz 3"),
        ("Quiz", "Quiz 3", "Quiz 3"),
        ("Quiz 1", "Quiz 10", "Quiz 1, Quiz 10"),
        ("Quiz 3 (17.25/20)", "Question2", "Quiz 3, Question 2"),
        ("", "Milestone 1", "Milestone 1"),
        ("", "Total Grade", ""),
        ("8/10", "93%", ""),
    ],
)
def test_item_name(kind: str, element: str, name: str) -> None:
    assert item_name(kind, element) == name


def lock_page(message: str) -> str:
    return f"<html><body><span id='ContentPlaceHolder1_msgLbl'>{message}</span></body></html>"


def test_pending_evaluations_are_the_names_after_the_last_colon() -> None:
    message = (
        "You have not evaluated the following staff members, to evaluate these "
        "Staff kindly access the 'Evaluate Staff' item from the Home Page or "
        "click here: Fake Lecturer One.Dr. Fake Two"
    )
    assert pending_evaluations(lock_page(message)) == [
        "Fake Lecturer One",
        "Dr. Fake Two",
    ]


@pytest.mark.parametrize("page", ["<html></html>", lock_page("click here: ")])
def test_no_lock_message_means_no_names(page: str) -> None:
    assert pending_evaluations(page) == []


def test_course_grades_slow_to_twelve_hours_above_the_limit() -> None:
    base = DEFAULT_CADENCES[Category.COURSE_GRADES]
    assert course_grades_cadence(COURSE_GRADES_SLOW_AFTER, base) == base
    slow = course_grades_cadence(COURSE_GRADES_SLOW_AFTER + 1, base)
    assert slow.normal == SLOW_COURSE_GRADES
