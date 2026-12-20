from datetime import datetime
from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.home import (
    CourseUnseen,
    UnseenContent,
    UnseenItem,
    parse_current_courses,
    parse_unseen,
)

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"


def fixture(name: str, page: str = "home") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def test_normal_page_lists_the_courses_in_cms_order() -> None:
    courses = parse_current_courses(fixture("normal"))

    assert courses == [
        Course("CSEN 401", "Example Programming Lab", 2617, 70, "Active"),
        Course("MATH 000", "Example Mathematics", 2618, 70, "Active"),
        Course("ENGL 000", "Example Writing", 2619, 70, "Active"),
    ]
    assert all(course.active for course in courses)


def test_student_without_courses_gets_an_empty_list() -> None:
    assert parse_current_courses(fixture("empty")) == []


def test_edge_rows_keep_names_codes_and_dropped_courses() -> None:
    courses = parse_current_courses(fixture("edge"))

    assert courses == [
        Course("DMET000", "Example Media (Lab | Tutorial)", 3001, 71, "Active"),
        Course("ARAB 000", "مقرر تجريبي للغة العربية", 3002, 71, "Active"),
        Course(
            "CSEN 000",
            "Example Course With A Very Long Name That Goes On And On For Testing "
            "Purposes Only",
            3003,
            71,
            "Canceled",
        ),
    ]
    assert [course.active for course in courses] == [True, True, False]


def test_missing_column_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_current_courses(fixture("layout_changed"))

    assert raised.value.code == "layout_changed"
    assert raised.value.page == "home"
    assert str(raised.value) == "The CMS layout of the home page changed."


def test_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_current_courses(fixture("does_not_exist", page="error_page"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The sidebar is gone: this isn't the page the parser knows.
        ('class="vertical-nav-menu"', 'class="side-menu"'),
        # Course links but no course table.
        ("GridViewcourses", "GridViewclasses"),
        # A course ID that isn't a number.
        ("<td>2618</td>", "<td>2618a</td>"),
        # A season ID in another script's digits.
        ("<td>70</td>", "<td>٧٠</td>"),
        # A name without the "(|CODE|) Name (ID)" shape.
        ("(|MATH 000|) Example Mathematics (2618)", "Example Mathematics"),
        # An empty Active cell.
        ("<td>Active</td>", "<td> </td>"),
        # A row with a missing cell.
        ("<td>Example Season 2026</td>", ""),
    ],
)
def test_unexpected_structure_is_a_layout_change(old: str, new: str) -> None:
    html = fixture("normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_current_courses(html.replace(old, new, 1))


def test_unseen_counts_and_latest_items_in_cms_order() -> None:
    unseen = parse_unseen(fixture("unseen_normal"))

    assert unseen.courses == (
        CourseUnseen("MATH 000", "Example Mathematics", 2618, 2, 20),
        CourseUnseen("CSEN 401", "Example Programming Lab", 2617, 3, 31),
        CourseUnseen("ENGL 000", "Example Writing", 2619, 12, 12),
    )
    lab = ("CSEN 401", "Example Programming Lab", 2617)
    assert unseen.latest == (
        UnseenItem(
            *lab,
            "Lab 5 manual",
            "Lab manual",
            datetime(2026, 12, 14, 10, 5, 12),
            "dr.example",
        ),
        UnseenItem(
            "MATH 000",
            "Example Mathematics",
            2618,
            "Quiz 2",
            "Quiz",
            datetime(2026, 12, 13, 21, 30),
            "ta.example",
        ),
        UnseenItem(
            "ENGL 000",
            "Example Writing",
            2619,
            "Essay outline",
            "Assignment",
            datetime(2026, 12, 2, 13, 0),
            "dr.sample",
        ),
        UnseenItem(
            *lab,
            "Lecture 9",
            "Lecture slides",
            datetime(2026, 11, 30, 8, 15, 45),
            "dr.example",
        ),
    )


def test_everything_seen_is_empty() -> None:
    assert parse_unseen(fixture("unseen_empty")) == UnseenContent((), ())


def test_student_without_courses_has_no_unseen_content() -> None:
    # No current courses, and no unseen card at all.
    assert parse_unseen(fixture("empty")) == UnseenContent((), ())


def test_unseen_edge_rows_keep_text_and_column_order() -> None:
    unseen = parse_unseen(fixture("unseen_edge"))

    arabic = ("ARAB 000", "مقرر تجريبي للغة العربية", 3002)
    assert unseen == UnseenContent(
        courses=(
            CourseUnseen("DMET000", "Example Media (Lab | Tutorial)", 3001, 0, 7),
            CourseUnseen(*arabic, 2, 40),
        ),
        latest=(
            UnseenItem(
                *arabic,
                "واجب تجريبي (Part 1 | Part 2)",
                "Assignment",
                datetime(2027, 1, 5, 0, 0),
                "dr.example",
            ),
            UnseenItem(
                *arabic,
                "An Example Content Title That Goes On And On For Testing Purposes Only",
                "Other",
                datetime(2026, 12, 31, 23, 59, 59),
                "",
            ),
        ),
    )


def test_missing_unseen_column_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_unseen(fixture("unseen_layout_changed"))

    assert raised.value.page == "home"
    assert str(raised.value) == "The CMS layout of the home page changed."


def test_unseen_on_the_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_unseen(fixture("does_not_exist", page="error_page"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The sidebar is gone.
        ('class="vertical-nav-menu"', 'class="side-menu"'),
        # Counts table renamed: its tab holds a table the parser doesn't know.
        ('GridViewunseen"', 'GridViewunviewed"'),
        # Latest-items table renamed.
        ("GridViewunseencontent", "GridViewunviewedcontent"),
        # A count without the "unseen / total" shape.
        ("<td>2 / 20</td>", "<td>2 of 20</td>"),
        # More unseen than there is content.
        ("<td>3 / 31</td>", "<td>32 / 31</td>"),
        # A count in another script's digits.
        ("<td>12 / 12</td>", "<td>١٢ / 12</td>"),
        # A course without the "(|CODE|) Name (ID)" shape.
        (
            "<td>(|ENGL 000|) Example Writing (2619)</td><td>Essay",
            "<td>Example Writing</td><td>Essay",
        ),
        # A date in another format.
        ("12/14/2026 10:05:12 AM", "2026-12-14 10:05"),
        # An empty title or type.
        ("<td>Quiz 2</td>", "<td> </td>"),
        ("<td>Lecture slides</td>", "<td></td>"),
        # A row with a missing cell.
        ("<td>dr.sample</td>", ""),
        # A duplicated column.
        ('<th scope="col">Teacher</th>', '<th scope="col">Type</th>'),
    ],
)
def test_unexpected_unseen_structure_is_a_layout_change(old: str, new: str) -> None:
    html = fixture("unseen_normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_unseen(html.replace(old, new, 1))


def _without_table(html: str, pane: str) -> str:
    start = html.index("<table", html.index(f'id="{pane}"'))
    end = html.index("</table>", start) + len("</table>")
    return html[:start] + html[end:]


def test_unseen_items_without_their_table_are_a_layout_change() -> None:
    # The counts say there is unseen content, but the latest-items tab is empty.
    with pytest.raises(LayoutChanged):
        parse_unseen(_without_table(fixture("unseen_normal"), "tab-animated-1"))


def test_latest_items_without_counts_are_a_layout_change() -> None:
    with pytest.raises(LayoutChanged):
        parse_unseen(_without_table(fixture("unseen_normal"), "tab-animated-0"))


def test_missing_tabs_with_current_courses_is_a_layout_change() -> None:
    # The student has courses, but neither the unseen tables nor their tabs are there.
    html = fixture("unseen_empty").replace('id="tab-animated-', 'id="tab-other-')

    with pytest.raises(LayoutChanged):
        parse_unseen(html)
