"""Edited announcements, with what changed (T119, P13 R10, D10).

The CMS shows an edit only as an "Update: Announcement" row in the notification
feed (cms-reference). `fetch` reads the feed (`cms_feed.read_feed`, so a round
that also checks new content requests it once) and returns one `Item` per
course and season with update rows: its `seen` is the newest row's
notificationId (and time), so each new edit is news once (per announcement
block), and a row leaving the feed's window is not. The first check is the
silent baseline.

Only for news does `details` read anything else: that course's page, once per
course (none when the feed shows no update). The announcements block is stored
as the student's new `announcement_versions` row, with the diff from their
latest one (`AnnouncementHistory.record`, the same as the tools), so
`get_announcements` shows the same change later. The message is the course and
an excerpt of the diff (`messages.announcement_changed`); with no earlier
version, "announcement changed" only.

A version can already be stored when the check gets there: the student read the
page through their AI app first, or the last send failed and this is the retry.
Then the latest stored diff is used when it was stored at or after the update
row's time; else (the page shows no change, or nothing new is known) the message
has no excerpt.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from itertools import groupby
from zoneinfo import ZoneInfo

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.notify.checks import Item, Sessions, Student
from giu_cms_mcp.notify.cms_feed import course_label, is_announcement_update, read_feed
from giu_cms_mcp.notify.messages import announcement_changed
from giu_cms_mcp.parsers.announcements import history_markdown
from giu_cms_mcp.parsers.course_page import (
    PAGE,
    CoursePage,
    course_page_path,
    parse_course_page,
)
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.notifications import Notification
from giu_cms_mcp.store.announcements import AnnouncementHistory
from giu_cms_mcp.store.notifications import Category, Upstream

CMS_TIME_ZONE = ZoneInfo("Africa/Cairo")
"""The feed's times are CMS local time with no zone (cms-reference)."""


def update_items(rows: Sequence[Notification]) -> list[Item]:
    """One item per course and season with "Update: Announcement" rows."""

    def course(row: Notification) -> tuple[int, int]:
        return row.course_id, row.season_id

    updates = sorted(filter(is_announcement_update, rows), key=course)
    items = []
    for (course_id, season_id), group in groupby(updates, key=course):
        newest = max(group, key=lambda row: row.notification_id)
        label = course_label(newest)
        items.append(
            Item(
                key=("announcements", str(course_id), str(season_id)),
                seen=(str(newest.notification_id), newest.posted_at.isoformat()),
                message=announcement_changed(label, None),
                course=label,
                label="Announcement changed",
                event=("update", str(newest.notification_id)),
            )
        )
    return items


class AnnouncementChangesCheck:
    """`Category.ANNOUNCEMENT_CHANGES`: with the feed, every 15 minutes."""

    category: str = Category.ANNOUNCEMENT_CHANGES
    upstream: Upstream = Upstream.CMS

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        return update_items(await read_feed(sessions))

    async def details(
        self, sessions: Sessions, student: Student, items: Sequence[Item]
    ) -> Sequence[Item]:
        client = await sessions.cms()
        history = AnnouncementHistory(student.engine, clock=student.now)
        found = []
        for item in items:
            _, course_id, season_id = item.key
            page = await _course_page(client, int(course_id), int(season_id))
            if page is None:
                continue
            posted_at = datetime.fromisoformat(item.seen[1]).replace(
                tzinfo=CMS_TIME_ZONE
            )
            diff = await asyncio.to_thread(
                _record, history, str(student.user_id), page, posted_at
            )
            found.append(replace(item, message=announcement_changed(item.course, diff)))
        return found


async def _course_page(
    client: CmsClient, course_id: int, season_id: int
) -> CoursePage | None:
    """The course page, or `None` when the CMS no longer shows it."""
    response = await asyncio.to_thread(
        client.get, course_page_path(course_id, season_id), allow_redirects=False
    )
    response.raise_for_status()
    try:
        page = parse_course_page(response.text)
    except NotFound:
        return None
    if (page.course_id, page.season_id) != (course_id, season_id):
        raise LayoutChanged(PAGE)
    return page


def _record(
    history: AnnouncementHistory, user_id: str, page: CoursePage, posted_at: datetime
) -> str | None:
    """Store the page's announcements; the diff to send, if one is known."""
    stored = history.record(
        user_id,
        page.course_id,
        page.season_id,
        history_markdown(page.announcements_html),
    )
    latest = history.latest(user_id, page.course_id, page.season_id)
    if latest is None or (not stored and latest.seen_at < posted_at):
        return None
    return latest.diff
