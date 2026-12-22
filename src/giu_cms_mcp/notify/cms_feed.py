"""New CMS content and announcements, from the notification feed (T118, P13 R9).

One request per check: `AllNotification.aspx`, parsed by the feed parser (T022).
Each row is an `Item` keyed by its notificationId, with `feed_id` set, so the
framework sends only rows above the highest notificationId stored in
`notify_seen_feed` and the first check is a silent baseline (`checks.evaluate`).

"Update: Announcement" rows (an edited announcement) are left to T119. The
detail page (`NotificationStn.aspx`) is never requested: the notifier's
allow-list doesn't name it (D18 decision 3.3).
"""

import asyncio
import re
from collections.abc import Sequence
from datetime import datetime

from giu_cms_mcp.notify.checks import Item, Sessions
from giu_cms_mcp.notify.messages import render
from giu_cms_mcp.parsers.notifications import (
    NOTIFICATIONS_PATH,
    Notification,
    parse_notifications,
)
from giu_cms_mcp.store.notifications import Category, Upstream

_KINDS = {
    "content": "new content",
    "announcement": "new announcement",
    "week": "new week",
}
_WEEK = re.compile(r"\bWeek:\s*(\d{1,2}/\d{1,2}/\d{4})\b")


def is_announcement_update(row: Notification) -> bool:
    """An edited announcement: "Update: Announcement" (cms-reference)."""
    return row.type.strip().lower() == "announcement" and (
        row.title.strip().lower().startswith("update:")
        or "was updated" in row.details.lower()
    )


def course_label(row: Notification) -> str:
    return row.course_code or row.course_name


def feed_message(row: Notification) -> str:
    """E.g. "📢 CSEN 401: new content: Lab 6 manual" (P13 R9)."""
    kind = row.type.strip()
    label = _KINDS.get(kind.lower(), f"new {kind.lower()}")
    item = row.title
    if kind.lower() == "week":
        week = _week_start(row.details)
        if week is not None:
            item = f"{week.day} {week:%b %Y}"
    return render("cms_feed_row", course=course_label(row), kind=label, item=item)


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
        feed_id=row.notification_id,
    )


class CmsFeedCheck:
    """`Category.CMS_CONTENT`: every 15 minutes, one GET of the feed."""

    category: str = Category.CMS_CONTENT
    upstream: Upstream = Upstream.CMS

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        client = await sessions.cms()
        response = await asyncio.to_thread(
            client.get, NOTIFICATIONS_PATH, allow_redirects=False
        )
        response.raise_for_status()
        rows = parse_notifications(response.text)
        return [feed_item(row) for row in rows if not is_announcement_update(row)]
