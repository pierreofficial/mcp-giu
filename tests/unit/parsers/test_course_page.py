import re
from datetime import date
from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.course_page import (
    ContentItem,
    CoursePage,
    Week,
    course_page_path,
    parse_course_page,
)
from giu_cms_mcp.parsers.errors import LayoutChanged

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"
UPLOADS = "/Uploads/70/2617/"


def fixture(name: str, page: str = "course_page") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def test_normal_page_has_the_course_and_its_weeks_newest_first() -> None:
    page = parse_course_page(fixture("normal"))

    assert (
        page.course_id,
        page.season_id,
        page.code,
        page.name,
        page.season_title,
    ) == (
        2617,
        70,
        "CSEN 401",
        "Example Programming Lab",
        "Winter 2026",
    )
    assert page.announcements_html.startswith("<p><strong>Welcome</strong>")
    assert "<table>" in page.announcements_html
    assert page.weeks == (
        Week(
            date(2026, 11, 30),
            "Lab 5 moved to Tuesday.",
            "Week 9 - Example topics",
            (
                ContentItem(
                    5001,
                    1,
                    "Lecture 9 slides",
                    "Lecture slides",
                    "",
                    UPLOADS + "9001/GIU_2617_70_9001_20261130120000.pdf",
                    None,
                    (),
                    True,
                ),
                ContentItem(
                    5002,
                    2,
                    "Project spec",
                    "Project",
                    "Fake description of the project milestone.",
                    UPLOADS + "9001/GIU_2617_70_9001_20261130123000.zip",
                    None,
                    (),
                    False,
                ),
                ContentItem(
                    5003,
                    3,
                    "Lecture 9 recording",
                    "VoD",
                    "",
                    None,
                    UPLOADS + "9001/GIU_2617_70_9001_20261130140000.mp4",
                    (),
                    True,
                ),
                ContentItem(
                    5004,
                    4,
                    "Project submission",
                    "Other",
                    "Submit with the form and push to the repository.",
                    None,
                    None,
                    (
                        "https://forms.example.com/submit",
                        "https://github.com/example/project",
                    ),
                    True,
                ),
            ),
        ),
        Week(
            date(2026, 11, 23),
            "",
            "Week 8 - More example topics",
            (
                ContentItem(
                    4990,
                    1,
                    "Tutorial 8",
                    "Tutorial notes",
                    "",
                    UPLOADS + "9000/GIU_2617_70_9000_20261123090000.pptx",
                    None,
                    (),
                    True,
                ),
            ),
        ),
    )


def test_file_name_and_type_come_from_the_file_or_video_url() -> None:
    items = parse_course_page(fixture("normal")).weeks[0].items

    assert [(item.file_name, item.file_type) for item in items] == [
        ("GIU_2617_70_9001_20261130120000.pdf", "pdf"),
        ("GIU_2617_70_9001_20261130123000.zip", "zip"),
        ("GIU_2617_70_9001_20261130140000.mp4", "mp4"),
        (None, None),
    ]


def test_course_without_weeks_has_an_empty_list() -> None:
    assert parse_course_page(fixture("empty")) == CoursePage(
        1200, 64, "ENGL 101", "Example Writing", "", "", ()
    )


def test_edge_items_and_empty_week() -> None:
    page = parse_course_page(fixture("edge"))

    assert (page.code, page.name, page.season_id) == (
        "ARAB 201",
        "لغة عربية - مثال",
        67,
    )
    assert page.announcements_html == '<p dir="rtl">مرحبا بكم في المقرر</p>'
    first, empty = page.weeks
    assert (first.start, first.announcement) == (date(2025, 3, 2), "الواجب الأول")
    assert first.items == (
        ContentItem(
            7101,
            12,
            "Assignment 1 - Part A - a very long example title that keeps going to check "
            "nothing is cut off",
            "Assignment",
            "Read section 2 first. Then this.",
            # Another course's upload path and an old file name: kept as the CMS gives them.
            "/Uploads/61/2999/8001/GUC_1_2_3_2023-02-27T10_11_12_4.PDF",
            None,
            ("https://example.com/x",),
            None,
        ),
        ContentItem(
            7102,
            13,
            "ملخص الدرس",
            "Supplementary notes",
            "",
            None,
            None,
            ("https://drive.example.com/file/abc",),
            True,
        ),
    )
    assert first.items[0].file_type == "pdf"
    assert first.items[1].file_name is None
    assert empty == Week(date(2025, 2, 23), "", "", ())


def test_week_heading_without_a_date_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_course_page(fixture("layout_changed"))

    assert raised.value.code == "layout_changed"
    assert raised.value.page == "course"


@pytest.mark.parametrize("name", ["does_not_exist", "unhandled_exception"])
def test_error_page_is_not_found(name: str) -> None:
    with pytest.raises(NotFound):
        parse_course_page(fixture(name, page="error_page"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # No hidden course ID.
        ('_HiddenFieldcourseid"', '_HiddenFieldcourse"'),
        # A season ID that isn't a number.
        ('HiddenFieldseasonid" value="70"', 'HiddenFieldseasonid" value="7O"'),
        # A course label for another course.
        ("Example Programming Lab (2617)", "Example Programming Lab (2618)"),
        # A course label without the "(|CODE|) Name (ID)" shape.
        ("(|CSEN 401|) Example Programming Lab (2617)", "Example Programming Lab"),
        # No announcements block.
        ("ContentPlaceHoldercontent_desc", "ContentPlaceHoldercontent_news"),
        # A week count that doesn't match the weeks.
        ('Labeltotalweeks">2<', 'Labeltotalweeks">3<'),
        # Weeks no longer marked: cards outside any week.
        ("card mb-5 weeksdata", "card mb-5 weeks"),
        # A date that doesn't exist.
        ("Week: 2026-11-30", "Week: 2026-11-31"),
        # A week without its Description label.
        ("<strong>Description</strong>", "<strong>Summary</strong>"),
        # An item heading without its number.
        ("<strong>2 - Project spec</strong>", "<strong>Project spec</strong>"),
        # An item without its type.
        ("</strong> (Project)", "</strong> Project"),
        # A download link for another item.
        (
            'id="download" download class="btn btn-primary contentbtn" data-contentid="5001"',
            'id="download" download class="btn btn-primary contentbtn" data-contentid="5002"',
        ),
        # An item without its video button.
        ('class="btn btn-primary vodbutton contentbtn"', 'class="btn btn-primary"'),
    ],
)
def test_unexpected_structure_is_a_layout_change(old: str, new: str) -> None:
    html = fixture("normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_course_page(html.replace(old, new, 1))


def with_announcements(html: str) -> str:
    """The normal page with `html` as its announcements block."""
    page, count = re.subn(
        r'(<div id="[A-Za-z_]+content_desc">).*?</table>\s*</div>',
        lambda match: f"{match[1]}{html}</div>",
        fixture("normal"),
        flags=re.DOTALL,
    )
    assert count == 1
    return page


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        # Blocks inside inline elements stay there.
        ("<span>a<div>b<p>c</p></div></span>", "<span>a<div>b<p>c</p></div></span>"),
        # Unclosed tags are closed.
        ("<p>one<p>two<b>three", "<p>one</p><p>two<b>three</b></p>"),
        # A table ends the paragraph it is in.
        (
            "<p>a<table><tr><td>b</table>c",
            "<p>a</p><table><tr><td>b</td></tr></table>c",
        ),
        # Only `&`, `<` and `>` stay entities; `&nbsp;` is the character itself.
        (
            '<a href="?a=1&amp;b=2">x&nbsp;y</a> &lt;3 &eacute; &amp;',
            '<a href="?a=1&amp;b=2">x\xa0y</a> &lt;3 é &amp;',
        ),
        ("a<br>b<!-- c --><img src='d'>", 'a<br/>b<!-- c --><img src="d"/>'),
        # Word's namespaced elements.
        ("<p>a<o:p>&nbsp;</o:p></p>", "<p>a<o:p>\xa0</o:p></p>"),
    ],
)
def test_announcements_html_of_untidy_pages(html: str, expected: str) -> None:
    page = parse_course_page(with_announcements(html))

    assert page.announcements_html == expected
    assert page.weeks == parse_course_page(fixture("normal")).weeks


@pytest.mark.parametrize(
    "html",
    [
        # Nested deeper than libxml2's normal limit of 256.
        "<div><b>" * 500 + "x" + "</b></div>" * 500,
        # A pasted email ends the document early: libxml2 2.14 puts the rest of
        # the page in a second `<html>` element.
        "<html><body><p>x</p></body></html>",
        # After an unclosed attribute, lxml's `iter("div")` misses most of the `div`s.
        "<p><a b='>x</a></p><p title='y'>z</p>",
    ],
)
def test_weeks_after_unusual_announcements_are_read(html: str) -> None:
    page = parse_course_page(with_announcements(html))

    assert page.weeks == parse_course_page(fixture("normal")).weeks


def test_page_nested_too_deep_is_never_cut_short() -> None:
    deep = "<div>" * 3000 + "x" + "</div>" * 3000
    html = fixture("normal").replace("</body>", f"{deep}</body>")
    try:
        page = parse_course_page(html)
    except LayoutChanged:
        return  # libxml2 2.14 stops at 2,048 levels
    assert page == parse_course_page(fixture("normal"))


@pytest.mark.parametrize("comment", ["<!-- new -->", "<![if !supportLists]>"])
def test_comment_in_an_item_heading_is_ignored(comment: str) -> None:
    html = fixture("normal")
    heading = "</strong> (Lecture slides)"
    assert heading in html

    page = parse_course_page(
        html.replace(heading, f"</strong>{comment}(Lecture slides)")
    )

    assert page == parse_course_page(html)


def test_hidden_and_unusual_text_in_an_announcement() -> None:
    html = fixture("normal")
    label = "<strong>Description</strong></div>"
    assert label in html
    before, after = html.split(label, 1)
    after = re.sub(
        r"<p[^>]*>",
        "<p>a\x00b<template><b>no</b></template><script>no</script> ",
        after,
        count=1,
    )

    week = parse_course_page(f"{before}{label}{after}").weeks[0]

    # What a NUL becomes depends on the version of libxml2.
    assert week.description[:3] in ("a b", "a\ufffdb")
    assert "no" not in week.description[:5]


def test_course_page_path_works_for_any_season() -> None:
    assert (
        course_page_path(2617, 70) == "/apps/student/CourseViewStn.aspx?id=2617&sid=70"
    )
