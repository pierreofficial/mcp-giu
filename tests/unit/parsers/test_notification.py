from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.notification import NotificationDetail, parse_notification

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"
PREFIX = "ContentPlaceHolderright_ContentPlaceHoldercontent_"


def fixture(name: str, page: str = "notification") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def test_normal_page_gives_every_field() -> None:
    assert parse_notification(fixture("normal")) == NotificationDetail(
        notification_id=50123,
        title="Update: Announcement",
        flag="Normal",
        summary="Announcement",
        details_html=(
            "Announcement was updated in course: '(|ENGL 000|) Example Writing (2619)'"
        ),
    )


def test_empty_fields_are_empty_strings() -> None:
    detail = parse_notification(fixture("empty"))

    assert detail.notification_id == 50125
    assert detail.title == "Update: Announcement"
    assert (detail.flag, detail.summary, detail.details_html) == ("", "", "")


def test_edge_page_keeps_the_details_html_and_normalises_the_title() -> None:
    detail = parse_notification(fixture("edge"))

    assert detail.notification_id == 50126
    assert detail.title.startswith("Reminder: *Quiz 1* & [Lab] _grades_ for ")
    assert "  " not in detail.title
    assert (detail.flag, detail.summary) == ("Important", "Content")
    assert detail.details_html.startswith("<p>Dear students, <b>Quiz 1</b>")
    assert "<table>" in detail.details_html


def test_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_notification(fixture("does_not_exist", page="error_page"))


def test_layout_changed_fixture_is_layout_changed() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_notification(fixture("layout_changed"))
    assert raised.value.page == "notification"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('class="vertical-nav-menu"', 'class="side-menu"'),
        (f'id="{PREFIX}HiddenFieldid"', f'id="{PREFIX}HiddenFieldKey"'),
        ('value="50123"', 'value="abc"'),
        ('<input type="hidden"', '<span type="hidden"'),
        (f'id="{PREFIX}LabelFlagged"', f'id="{PREFIX}LabelFlag"'),
        (f'id="{PREFIX}LabelAnnoData"', f'id="{PREFIX}LabelSummary"'),
        (f'id="{PREFIX}desc"', f'id="{PREFIX}description"'),
        (">Update: Announcement<", "> <"),
        (
            f'<span id="{PREFIX}Label3">',
            f'<span id="{PREFIX}LabelTitle">Again</span><span id="{PREFIX}Label3">',
        ),
    ],
    ids=[
        "no-sidebar",
        "no-hidden-id",
        "id-not-a-number",
        "hidden-id-not-an-input",
        "no-flag",
        "no-summary",
        "no-details",
        "empty-title",
        "two-titles",
    ],
)
def test_structure_changes_are_layout_changed(old: str, new: str) -> None:
    html = fixture("normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_notification(html.replace(old, new))
