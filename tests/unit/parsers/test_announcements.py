"""Tests for the announcements-block-to-Markdown converter (T018)."""

from pathlib import Path

import pytest

from giu_cms_mcp.parsers.announcements import NO_ANNOUNCEMENTS, announcements_markdown
from giu_cms_mcp.parsers.course_page import parse_course_page

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"


def fixture(name: str, page: str = "announcements") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


NORMAL = """\
### Course announcements

**Quiz 1** is on *Sunday 2026-12-27* at 10:00 in the lecture hall.

TA office hours:

| TA | Day | Time | Room |
|---|---|---|---|
| Dr. Example | Monday | 10:00 - 12:00 | C0.001 |
| Eng. Sample | Tuesday | 14:00 - 15:30 | C0.002 |

Submit Assignment 1 through [this form](https://forms.example.com/assignment-1) and read the \
[course outline](https://cms.giu-uni.de/Uploads/70/2617/9999/GIU_2617_70_9999_20261130120000.pdf).

- Bring your **student card**.
- Calculators are allowed."""


def test_normal_keeps_headings_emphasis_links_lists_and_the_office_hours_table() -> (
    None
):
    assert announcements_markdown(fixture("normal")) == NORMAL


def test_course_page_announcements_become_markdown_end_to_end() -> None:
    page = parse_course_page(fixture("normal", "course_page"))
    markdown = announcements_markdown(page.announcements_html)
    assert "**Welcome**" in markdown
    assert "*Sunday*" in markdown
    assert "](https://" in markdown
    assert "|---|" in markdown
    assert "<" not in markdown.replace("\\<", "")


@pytest.mark.parametrize("html", ["", "   \n ", fixture("empty")])
def test_empty_block_reports_no_announcements(html: str) -> None:
    assert announcements_markdown(html) == NO_ANNOUNCEMENTS == "_No announcements._"


def test_empty_course_page_block_reports_no_announcements() -> None:
    page = parse_course_page(fixture("empty", "course_page"))
    assert announcements_markdown(page.announcements_html) == NO_ANNOUNCEMENTS


def test_arabic_course_page_text_is_kept() -> None:
    page = parse_course_page(fixture("edge", "course_page"))
    assert announcements_markdown(page.announcements_html) == "مرحبا بكم في المقرر"


@pytest.fixture(scope="module")
def edge() -> str:
    return announcements_markdown(fixture("edge"))


def test_google_docs_wrapper_is_not_bold_and_rtl_text_is_kept(edge: str) -> None:
    assert edge.startswith(
        "## إعلان هام\n\nالاختبار القصير يوم **الثلاثاء** بدلا من الأحد.\n\n"
    )


def test_line_breaks_are_hard_breaks_and_double_breaks_split_paragraphs(
    edge: str,
) -> None:
    expected = "**Evaluation slots** moved.\\\nCheck your slot below.\n\nSlots are 15 minutes long."
    assert expected in edge


def test_spanned_cells_are_filled_and_cell_breaks_joined(edge: str) -> None:
    assert (
        "| Group | Day | Slots |\n"
        "|---|---|---|\n"
        "| T1 | Sunday | 09:00; 09:15 |\n"
        "| T1 | Monday | 11:00 |\n"
        "| Any other group |  | [ask on the course page]"
        "(https://cms.giu-uni.de/apps/student/CourseViewStn.aspx?id=2617&sid=70) |"
    ) in edge


def test_lists_nest_and_unsafe_links_keep_only_their_text(edge: str) -> None:
    assert (
        "1. Read the rules first.\n"
        "2. Use the [tool](https://example.com/a%20b%281%29)\n"
        "   - version `2|3`\n"
        "3. Done."
    ) in edge
    assert "javascript" not in edge


def test_markdown_and_html_in_text_are_escaped(edge: str) -> None:
    assert (
        "Write \\*stars\\*, \\_underscores\\_ and \\<script>alert(1)\\</script>" in edge
    )
    assert "\\# not a heading\\\n1\\. not a list\\\n\\- not a list either" in edge


def test_scripts_styles_and_comments_are_dropped(edge: str) -> None:
    for leaked in ("document.title", "color: red", "staff comment", "<style"):
        assert leaked not in edge
    assert "<script" not in edge.replace("\\<script", "")


def test_images_iframes_layout_tables_and_bare_links(edge: str) -> None:
    assert (
        "schedule ![plan](https://cms.giu-uni.de/Uploads/70/2617/9999/plan.png)" in edge
    )
    assert "data:" not in edge
    assert "\n\n<https://forms.example.com/register>\n\n" in edge
    assert "\n\nLayout table with one cell.\n\n" in edge
    assert edge.endswith(
        "[https://example.com/long](https://example.com/long) and <mailto:ta@example.com>"
    )


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ('<a href="javascript:alert(1)">x</a>', "x"),
        ('<a href=" JaVaScRiPt:alert(1)">x</a>', "x"),
        ('<a href="java\nscript:alert(1)">x</a>', "x"),
        ('<a href="vbscript:msgbox(1)">x</a>', "x"),
        ('<a href="data:text/html,<b>x</b>">x</a>', "x"),
        ('<a href="#top">x</a>', "x"),
        (
            '<a href="https://e.com/x)](javascript:y">x</a>',
            "[x](https://e.com/x%29]%28javascript:y)",
        ),
        (
            '<a href="https://e.com/"><a href="https://f.com/">x</a></a>',
            "<https://e.com/>[x](https://f.com/)",
        ),
        ('<img src="javascript:alert(1)" alt="pic">', "pic"),
        (
            '<img src="x" onerror="alert(1)">',
            "![](https://cms.giu-uni.de/apps/student/x)",
        ),
        ('<div onclick="alert(1)">hi</div>', "hi"),
        ("<svg><script>alert(1)</script></svg>ok", "ok"),
        ("<p>a &amp; b &lt;i&gt;c&lt;/i&gt;</p>", "a & b \\<i>c\\</i>"),
    ],
)
def test_unsafe_markup_never_passes_through(html: str, expected: str) -> None:
    assert announcements_markdown(html) == expected


@pytest.mark.parametrize(
    ("html", "min_level", "expected"),
    [
        ("<h1>A</h1><h3>B</h3>", 4, "#### A\n\n###### B"),
        ("<h2>A</h2><h5>B</h5><h6>C</h6>", 3, "### A\n\n###### B\n\n###### C"),
        ("<h4>A</h4><h5>B</h5>", 3, "#### A\n\n##### B"),
        ("<h3>A</h3>", 1, "### A"),
        ("<p>no headings</p>", 4, "no headings"),
    ],
    ids=["shift-down", "clamped-at-6", "already-low-enough", "default", "none"],
)
def test_min_level_moves_headings_down_together(
    html: str, min_level: int, expected: str
) -> None:
    assert announcements_markdown(html, min_level=min_level) == expected


@pytest.mark.parametrize("min_level", [0, 7])
def test_min_level_outside_1_to_6_is_rejected(min_level: int) -> None:
    with pytest.raises(ValueError):
        announcements_markdown("<h1>A</h1>", min_level=min_level)
