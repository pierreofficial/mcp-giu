from datetime import datetime
from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.notifications import Notification, parse_notifications

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"


def fixture(name: str, page: str = "notifications") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def test_normal_feed_lists_every_row_newest_first() -> None:
    notifications = parse_notifications(fixture("normal"))

    assert len(notifications) == 25
    assert notifications[0] == Notification(
        notification_id=50125,
        title="Lab 25 manual",
        type="Content",
        details=(
            "New content has been added to course: '(|CSEN 401|) Example "
            "Programming Lab (2617)', Content Name: Lab 25 manual"
        ),
        posted_at=datetime(2026, 12, 19, 14, 5, 0),
        poster="dr.example",
        course_code="CSEN 401",
        course_name="Example Programming Lab",
        course_id=2617,
        season_id=70,
    )
    assert notifications[1].type == "Week"
    assert notifications[1].posted_at == datetime(2026, 12, 18, 8, 58, 0)
    assert [n.notification_id for n in notifications] == list(range(50125, 50100, -1))
    assert {n.course_id for n in notifications} == {2617, 2618, 2619}
    assert {n.type for n in notifications} == {"Content", "Week", "Announcement"}


def test_header_only_table_is_an_empty_feed() -> None:
    assert parse_notifications(fixture("empty")) == []


def test_edge_rows_keep_text_codes_dates_and_seasons() -> None:
    notifications = parse_notifications(fixture("edge"))

    assert [n.notification_id for n in notifications] == [60003, 60002, 40001]
    first, arabic, old = notifications
    assert first.title == "Lab | Tutorial *2* <draft> [v2]"
    assert first.course_code == "DMET000"
    assert first.course_name == "Example Media (Lab | Tutorial)"
    assert first.posted_at == datetime(2027, 1, 2, 0, 0, 0)
    assert first.poster == "ta_sample"
    assert arabic.title == "إعلان هام عن الامتحان"
    assert arabic.course_name == "مقرر تجريبي"
    assert arabic.posted_at == datetime(2026, 12, 31, 12, 30, 15)
    assert (old.course_id, old.season_id) == (2990, 65)
    assert old.posted_at == datetime(2026, 7, 5, 23, 59, 59)


def test_missing_column_is_a_layout_change() -> None:
    with pytest.raises(LayoutChanged) as raised:
        parse_notifications(fixture("layout_changed"))

    assert raised.value.page == "notifications"
    assert str(raised.value) == "The CMS layout of the notifications page changed."


def test_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_notifications(fixture("does_not_exist", page="error_page"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The sidebar is gone: this isn't the page the parser knows.
        ('class="vertical-nav-menu"', 'class="side-menu"'),
        # No feed table at all.
        ('id="grv_CourseContentCount"', 'id="grv_Other"'),
        # A notificationId that isn't a number.
        ("<td>50124</td>", "<td>50124a</td>"),
        # A season ID in another script's digits.
        ("<td>70</td>", "<td>٧٠</td>"),
        # A date in another format.
        ("12/19/2026 2:05:00 PM", "2026-12-19 14:05"),
        # A course without the "(|CODE|) Name (ID)" shape.
        (
            "<td>(|MATH 000|) Example Mathematics (2618)</td>",
            "<td>Example Mathematics</td>",
        ),
        # An empty title.
        ("<td>Lab 25 manual</td>", "<td> </td>"),
        # A row with a missing cell.
        ("<td>dr.example</td>", ""),
        # A duplicated column header.
        ('<th scope="col">Details</th>', '<th scope="col">Title</th>'),
    ],
)
def test_structure_changes_are_layout_changes(old: str, new: str) -> None:
    html = fixture("normal")
    assert old in html

    with pytest.raises(LayoutChanged):
        parse_notifications(html.replace(old, new, 1))
