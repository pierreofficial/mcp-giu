"""New CMS content and announcements, from the notification feed (T118, P13 R9).

One request per check: `AllNotification.aspx`, parsed by the feed parser (T022).
Each row is an `Item` keyed by its notificationId, with `feed_id` set, so the
framework sends only rows above the highest notificationId stored in
`notify_seen_feed` and the first check is a silent baseline (`checks.evaluate`).

"Update: Announcement" rows (an edited announcement) are left to T119's
`AnnouncementChangesCheck`, which reads the same feed: `read_feed` keeps a
round's feed for its client, so a round checking both categories requests the
page once. The detail page (`NotificationStn.aspx`) is never requested: the
notifier's allow-list doesn't name it (D18 decision 3.3).
"""

import asyncio
import re
import weakref
from collections.abc import Sequence
from datetime import datetime

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.notify.checks import Item, Sessions
from giu_cms_mcp.notify.messages import course_title, render
from giu_cms_mcp.parsers.notifications import (
    NOTIFICATIONS_PATH,
    Notification,
    parse_notifications,
)
from giu_cms_mcp.store.notifications import Category, Upstream

_WEEK = re.compile(r"\bWeek:\s*(\d{1,2}/\d{1,2}/\d{4})\b")


def is_announcement_update(row: Notification) -> bool:
    """An edited announcement: "Update: Announcement" (cms-reference)."""
    return row.type.strip().lower() == "announcement" and (
        row.title.strip().lower().startswith("update:")
        or "was updated" in row.details.lower()
    )


def course_label(row: Notification) -> str:
    return course_title(row.course_name, row.course_code)


def feed_message(row: Notification) -> str:
    """The row's own message: what is new, its course and its title, or a week's
    start date (P13 R9)."""
    course = course_label(row)
    week = _week(row)
    if week is not None:
        return render("cms_feed_week", course=course, date=week)
    return render("cms_feed_row", course=course, kind=_kind(row), item=row.title)


def feed_line(row: Notification) -> str:
    """The row in a list of several, e.g. "New content: Lab 6 manual"."""
    return render("cms_feed_line", kind=_kind(row), item=_week(row) or row.title)


def _kind(row: Notification) -> str:
    return row.type.strip().lower() or "item"


def _week(row: Notification) -> str | None:
    """A week row's start date, e.g. "20 Dec 2026"; `None` for another row or a
    date that can't be read."""
    start = _week_start(row.details) if _kind(row) == "week" else None
    return None if start is None else f"{start.day} {start:%b %Y}"


def _week_start(details: str) -> datetime | None:
    found = _WEEK.search(details)
    if found is None:
        return None
    try:
        return datetime.strptime(found.group(1), "%m/%d/%Y")
    except ValueError:
        return None


def feed_item(row: Notification) -> Item:
    return Item(
        key=(str(row.notification_id),),
        seen=(),
        message=feed_message(row),
        course=course_label(row),
        label=feed_line(row),
        feed_id=row.notification_id,
    )


class CmsFeedCheck:
    """`Category.CMS_CONTENT`: every 15 minutes, one GET of the feed."""

    category: str = Category.CMS_CONTENT
    upstream: Upstream = Upstream.CMS

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        rows = await read_feed(sessions)
        return [feed_item(row) for row in rows if not is_announcement_update(row)]


_FEEDS: dict[int, tuple[weakref.ref[CmsClient], list[Notification]]] = {}
"""Each round's feed, by `id` of its client, while the client lives."""


async def read_feed(sessions: Sessions) -> list[Notification]:
    """The feed's rows, requested once per round's client: a round's client is
    logged in for that round only, so a later round reads the page again."""
    client = await sessions.cms()
    key = id(client)
    found = _FEEDS.get(key)
    if found is not None and found[0]() is client:
        return found[1]
    response = await asyncio.to_thread(
        client.get, NOTIFICATIONS_PATH, allow_redirects=False
    )
    response.raise_for_status()
    rows = parse_notifications(response.text)
    _FEEDS[key] = (weakref.ref(client, lambda _: _FEEDS.pop(key, None)), rows)
    return rows
