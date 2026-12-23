"""The announcement change check's items and messages (T119, P13 R10)."""

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from giu_cms_mcp.announcement_diff import diff_announcements
from giu_cms_mcp.notify.announcement_changes import (
    AnnouncementChangesCheck,
    update_items,
)
from giu_cms_mcp.notify.cms_feed import CmsFeedCheck
from giu_cms_mcp.notify.messages import (
    ANNOUNCEMENT_EXCERPT_CHARS,
    FULL_ANNOUNCEMENT,
    announcement_changed,
    announcement_excerpt,
)
from giu_cms_mcp.parsers.announcements import history_markdown
from giu_cms_mcp.parsers.notifications import (
    NOTIFICATIONS_PATH,
    Notification,
    parse_notifications,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms"


COURSE = "Example Mathematics (MATH 000)"


def announcements(name: str) -> str:
    html = (FIXTURES / "announcements" / f"{name}.html").read_text(encoding="utf-8")
    return history_markdown(html)


def feed(name: str) -> str:
    return (FIXTURES / "notifications" / f"{name}.html").read_text(encoding="utf-8")


def update(**changes: object) -> Notification:
    base = Notification(
        notification_id=1,
        title="Update: Announcement",
        type="Announcement",
        details="Announcement updated in course: (|ENGL 000|) Example Writing (2619)",
        posted_at=datetime(2026, 12, 20, 9),
        poster="ta.sample",
        course_code="ENGL 000",
        course_name="Example Writing",
        course_id=2619,
        season_id=70,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_an_edit_reads_as_a_short_plain_excerpt() -> None:
    diff = diff_announcements(announcements("normal"), announcements("edited"))

    message = announcement_changed(COURSE, diff)

    head, course, blank, *excerpt, gap, tail = message.split("\n")
    assert (head, course) == ("✏️ Announcement changed", f"📚 {COURSE}")
    assert blank == gap == ""
    assert tail == FULL_ANNOUNCEMENT
    assert excerpt[0] == (
        "Changed: Quiz 1 is on Sunday 2026-12-27 at 10:00 in the lecture hall. → "
        "Quiz 1 is on Tuesday 2026-12-29 at 10:00 in the lecture hall."
    )
    assert "Added: The quiz covers lectures 1 to 4." in excerpt
    # Plain text: Telegram gets no Markdown marks, link targets or escapes.
    assert not any(mark in message for mark in ("**", "](", "\\|", "- "))


def test_a_long_change_is_cut_at_about_300_characters() -> None:
    for old, new in (("normal", "edge"), ("empty", "normal")):
        diff = diff_announcements(announcements(old), announcements(new))
        assert diff is not None
        assert len(diff) > ANNOUNCEMENT_EXCERPT_CHARS

        excerpt = announcement_excerpt(diff)

        assert len(excerpt) == ANNOUNCEMENT_EXCERPT_CHARS
        assert excerpt.endswith("…")
        assert "https://" not in excerpt
        message = announcement_changed(COURSE, diff)
        assert message.endswith(f"\n\n{excerpt}\n\n{FULL_ANNOUNCEMENT}")


def test_with_no_known_change_only_the_course_is_named() -> None:
    assert announcement_changed(COURSE, None) == (
        f"✏️ Announcement changed\n📚 {COURSE}"
    )
    assert announcement_changed(COURSE, "") == f"✏️ Announcement changed\n📚 {COURSE}"


def test_each_course_with_edits_is_one_item_with_its_newest_row() -> None:
    rows = [
        update(notification_id=7),
        update(notification_id=9, posted_at=datetime(2026, 12, 21, 8, 30)),
        update(notification_id=8, course_id=2618, course_code="MATH 000"),
        update(notification_id=10, title="Quiz moved", details="New announcement"),
        update(notification_id=11, type="Content", title="Lab 3"),
    ]

    items = update_items(rows)

    assert [item.key for item in items] == [
        ("announcements", "2618", "70"),
        ("announcements", "2619", "70"),
    ]
    engl = items[1]
    assert engl.seen == ("9", "2026-12-21T08:30:00")
    assert engl.course == "Example Writing (ENGL 000)"
    assert engl.label == "Announcement changed"
    assert engl.message == ("✏️ Announcement changed\n📚 Example Writing (ENGL 000)")
    assert engl.event == ("update", "9")
    assert engl.feed_id is None


def test_the_feed_fixtures_updates_become_items() -> None:
    rows = parse_notifications(feed("normal"))
    updates = [r for r in rows if r.title == "Update: Announcement"]

    items = update_items(rows)

    assert updates
    assert {item.key[1:] for item in items} == {
        (str(r.course_id), str(r.season_id)) for r in updates
    }


@dataclass
class Response:
    text: str

    def raise_for_status(self) -> None:
        pass


@dataclass(eq=False)
class Client:
    body: str
    gets: list[str] = field(default_factory=list)

    def get(self, path: str, **kwargs: object) -> Response:
        self.gets.append(path)
        return Response(self.body)


@dataclass
class Sessions:
    client: Client

    async def cms(self) -> Client:
        return self.client


def test_both_feed_checks_in_a_round_request_the_feed_once() -> None:
    client = Client(feed("normal"))
    sessions = Sessions(client)

    async def both() -> None:
        await CmsFeedCheck().fetch(sessions)  # type: ignore[arg-type]
        await AnnouncementChangesCheck().fetch(sessions)  # type: ignore[arg-type]

    asyncio.run(both())
    assert client.gets == [NOTIFICATIONS_PATH]

    # The next round has a new client, which reads the page again.
    later = Client(feed("normal"))
    asyncio.run(AnnouncementChangesCheck().fetch(Sessions(later)))  # type: ignore[arg-type]
    assert later.gets == [NOTIFICATIONS_PATH]
