from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.home import parse_current_courses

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
