from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.all_courses import Season, parse_all_courses
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.errors import LayoutChanged

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"


def fixture(name: str, page: str = "all_courses") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def test_normal_page_lists_every_season_in_cms_order() -> None:
    seasons = parse_all_courses(fixture("normal"))

    assert seasons == [
        Season(
            65,
            "Spring 2026",
            False,
            (
                Course("CSEN 301", "Example Data Structures", 2501, 65, "Active"),
                Course("PHYS 000", "Example Physics", 2502, 65, "Canceled"),
            ),
        ),
        Season(
            70,
            "Winter 2026",
            True,
            (
                Course("CSEN 401", "Example Programming Lab", 2617, 70, "Active"),
                Course("MATH 000", "Example Mathematics", 2618, 70, "Active"),
            ),
        ),
        Season(
            60,
            "Winter 2025",
            False,
            (Course("CSEN 101", "Example Introduction", 2401, 60, "Active"),),
        ),
    ]
    assert [c.active for c in seasons[0].courses] == [True, False]


def test_student_without_courses_gets_an_empty_list() -> None:
    assert parse_all_courses(fixture("empty")) == []


def test_edge_seasons_titles_and_rows() -> None:
    seasons = parse_all_courses(fixture("edge"))

    assert seasons == [
        Season(
            71,
            "Spring 2027",
            False,
            (
                Course("DMET000", "Example Media (Lab | Tutorial)", 3001, 71, "Active"),
                Course("ARAB 000", "مقرر تجريبي للغة العربية", 3002, 71, "Active"),
            ),
        ),
        Season(58, "", False, ()),
        Season(
            69,
            "Summer 2026",
            False,
            (
                Course(
                    "CSEN 000",
                    "Example Course With A Very Long Name That Goes On And On For "
                    "Testing Purposes Only",
                    2903,
                    69,
                    "Canceled",
                ),
            ),
        ),
    ]


def test_missing_column_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_all_courses(fixture("layout_changed"))

    assert raised.value.code == "layout_changed"
    assert raised.value.page == "all courses"
    assert str(raised.value) == "The CMS layout of the all courses page changed."


def test_course_links_without_season_tables_is_a_layout_change() -> None:
    html = fixture("normal").replace("GridView1_", "GridViewSeason_")

    with pytest.raises(LayoutChanged):
        parse_all_courses(html)


def test_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_all_courses(fixture("does_not_exist", page="error_page"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The sidebar is gone: this isn't the page the parser knows.
        ('class="vertical-nav-menu"', 'class="side-menu"'),
        # A season table outside a card.
        ("mb-3 card", "mb-3 panel"),
        # A card header without the season ID.
        ("Season : 65 , Title: Spring 2026", "Spring 2026"),
        # A season ID that isn't a number.
        ("Season : 65 ,", "Season : 6S ,"),
        # A row in another season than its card.
        ("<td>2401</td>\n              <td>60</td>", "<td>2401</td><td>61</td>"),
        # Two cards for the same season.
        ("Season : 60 ,", "Season : 65 ,"),
        # A course ID in another script's digits.
        ("<td>2618</td>", "<td>٢٦١٨</td>"),
        # A name without the "(|CODE|) Name (ID)" shape.
        ("(|MATH 000|) Example Mathematics (2618)", "Example Mathematics"),
        # An empty Active cell.
        ("<td>Canceled</td>", "<td> </td>"),
        # A row with a missing cell.
        ("<td>2501</td>", ""),
    ],
)
def test_unexpected_structure_is_a_layout_change(old: str, new: str) -> None:
    html = fixture("normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_all_courses(html.replace(old, new, 1))
