"""The CMS feed check's rows and messages (T118, P13 R9)."""

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import pytest

from giu_cms_mcp.cms.allow_list import CMS_HOST
from giu_cms_mcp.notify.allow_list import (
    NotifierBlockedRequestError,
    check_notifier_request,
)
from giu_cms_mcp.notify.cms_feed import (
    CmsFeedCheck,
    feed_message,
    is_announcement_update,
)
from giu_cms_mcp.parsers.notification import NOTIFICATION_PATH
from giu_cms_mcp.parsers.notifications import (
    NOTIFICATIONS_PATH,
    Notification,
    parse_notifications,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms" / "notifications"


def feed(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def row(**changes: object) -> Notification:
    base = Notification(
        notification_id=1,
        title="Midterm moved to Sunday",
        type="Announcement",
        details="New announcement in course: (|ENGL 000|) Example Writing (2619)",
        posted_at=datetime(2026, 12, 20, 9),
        poster="ta.sample",
        course_code="ENGL 000",
        course_name="Example Writing",
        course_id=2619,
        season_id=70,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_content_and_week_rows_read_as_in_p13() -> None:
    rows = {r.notification_id: r for r in parse_notifications(feed("normal"))}

    assert feed_message(rows[50125]) == (
        "📢 New content\n📚 Example Programming Lab (CSEN 401)\n📄 Lab 25 manual"
    )
    assert feed_message(rows[50124]) == (
        "📢 New week\n📚 Example Mathematics (MATH 000)\n📅 Week of 13 Dec 2026"
    )
    assert feed_message(rows[50117]) == (
        "📢 New week\n📚 Example Writing (ENGL 000)\n📅 Week of 6 Dec 2026"
    )


def test_a_new_announcement_reads_with_its_title() -> None:
    assert feed_message(row()) == (
        "📢 New announcement\n📚 Example Writing (ENGL 000)\n📄 Midterm moved to Sunday"
    )


def test_odd_rows_still_read() -> None:
    # A week row without a date, another type, no course code, Arabic text.
    assert feed_message(row(type="Week", title="New week", details="Week added")) == (
        "📢 New week\n📚 Example Writing (ENGL 000)\n📄 New week"
    )
    assert feed_message(row(type="Quiz", title="Quiz 2")) == (
        "📢 New quiz\n📚 Example Writing (ENGL 000)\n📄 Quiz 2"
    )
    assert feed_message(row(course_code="", title="محاضرة ٣")) == (
        "📢 New announcement\n📚 Example Writing\n📄 محاضرة ٣"
    )
    long = feed_message(row(title="x" * 500))
    assert len(long) < 200
    assert long.endswith("…")


def test_announcement_updates_are_left_to_t119() -> None:
    normal = parse_notifications(feed("normal"))
    updates = {r.notification_id for r in normal if is_announcement_update(r)}
    assert updates == {
        r.notification_id for r in normal if r.title == "Update: Announcement"
    }
    assert updates
    # The edge feed's update has an Arabic title: its details still say so.
    edge = [r for r in parse_notifications(feed("edge")) if r.type == "Announcement"]
    assert edge
    assert all(is_announcement_update(r) for r in edge)
    assert not is_announcement_update(row())
    assert not is_announcement_update(row(type="Content", title="Update: slides"))


@dataclass
class Response:
    text: str

    def raise_for_status(self) -> None:
        pass


@dataclass
class Client:
    body: str
    gets: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    def get(self, path: str, **kwargs: object) -> Response:
        self.gets.append((path, kwargs))
        return Response(self.body)


@dataclass
class Sessions:
    client: Client

    async def cms(self) -> Client:
        return self.client

    async def portal(self) -> object:
        raise AssertionError("the feed check never logs in to the portal")


def test_a_check_reads_only_the_feed_page() -> None:
    client = Client(feed("normal"))

    items = asyncio.run(CmsFeedCheck().fetch(Sessions(client)))  # type: ignore[arg-type]

    assert client.gets == [(NOTIFICATIONS_PATH, {"allow_redirects": False})]
    normal = parse_notifications(feed("normal"))
    assert [item.feed_id for item in items] == [
        r.notification_id for r in normal if not is_announcement_update(r)
    ]
    first = items[0]
    assert first.key == ("50125",)
    assert first.seen == ()
    assert first.course == "Example Programming Lab (CSEN 401)"
    assert first.label == "New content: Lab 25 manual"
    assert items[1].label == "New week: 13 Dec 2026"
    assert first.message == feed_message(normal[0])
    # The notifier's allow-list passes the feed and refuses the detail page,
    # which would mark the notification as seen (D18 decision 3.3).
    check_notifier_request("GET", f"https://{CMS_HOST}{NOTIFICATIONS_PATH}")
    with pytest.raises(NotifierBlockedRequestError):
        check_notifier_request("GET", f"https://{CMS_HOST}{NOTIFICATION_PATH}?id=50125")
