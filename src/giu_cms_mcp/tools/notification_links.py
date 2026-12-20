"""Link notifications to the course week and item they are about (P03 R16, T046).

A feed row says *what* changed ("Lab 5 manual", "New week added") but not where
it is. This module finds it on the course's parsed page, so a notification can
be shown as `New Lab 5 manual → Week 2026-11-30 → contentId: 1234`, which the
AI can act on directly.

Matching is by course, type and title (or date), and never guesses:

- The page must be the notification's course in its season.
- A `Content` notification matches the one item on the page whose title is the
  notification's title, compared with whitespace collapsed and case ignored. It
  links to that item's week and `contentId`.
- A `Week` notification matches the one week whose start is the date in its
  details (`Week: M/D/YYYY was added ...`). It links to the week only.
- Any other type (an announcement, for example) has nothing to link to.

No match, or several (two items with the same title, say), leaves the
notification unlinked: it is still shown, just without the arrows.

`link_title` is the title match on its own, for lists that give a course and an
item title but no `contentId`, such as the home page's latest content (T048):
callers pass the title without the CMS's leading `n - ` number.

`link_notifications` reads the course pages a list of notifications needs, each
once, from the per-user cache like `get_course` (T041). It is best effort: a
course page that can't be read leaves that course's notifications unlinked and
adds its error to the result; only a rejected password or connection stops it.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.session_pool import ReconnectRequired
from giu_cms_mcp.parsers.all_courses import Season
from giu_cms_mcp.parsers.course_page import CoursePage
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.notifications import Notification
from giu_cms_mcp.tools.course_arg import read_all_courses
from giu_cms_mcp.tools.courses import course_not_found, read_course_page
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_tool_error,
    escape_markdown,
    inline_id,
    oldest,
)
from giu_cms_mcp.user_context import UserContext

CONTENT = "content"
WEEK = "week"
_WEEK_DATE = re.compile(r"^\s*Week:\s*([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})\b")


@dataclass(frozen=True)
class Link:
    """Where a notification's item is on its course page."""

    week: date
    """The start of the week, as the course page shows it."""
    content_id: int | None = None
    """The item's `contentId`, or None when the link is to the week itself."""


def normalise_title(title: str) -> str:
    """`title` as titles are compared: whitespace collapsed, case ignored."""
    return " ".join(title.split()).casefold()


def link_title(page: CoursePage, title: str) -> Link | None:
    """The week and `contentId` of the one item on `page` titled `title`.

    None when no item has that title, or when several do.
    """
    wanted = normalise_title(title)
    if not wanted:
        return None
    found = [
        Link(week.start, item.content_id)
        for week in page.weeks
        for item in week.items
        if normalise_title(item.title) == wanted
    ]
    return found[0] if len(found) == 1 else None


def link_week(page: CoursePage, start: date) -> Link | None:
    """The one week on `page` starting on `start`, or None."""
    found = [week for week in page.weeks if week.start == start]
    return Link(start) if len(found) == 1 else None


def week_date(details: str) -> date | None:
    """The date a `Week` notification's details name (`Week: 12/13/2026 was
    added ...`), or None when they don't start with one."""
    found = _WEEK_DATE.match(details)
    if found is None:
        return None
    month, day, year = (int(part) for part in found.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def needs_page(notification: Notification) -> bool:
    """Whether `notification` is a type that can link to its course page."""
    return notification.type.strip().casefold() in (CONTENT, WEEK)


def link_notification(notification: Notification, page: CoursePage) -> Link | None:
    """Where `notification` points on `page`, or None when it can't be matched
    to exactly one item (or week). See the module docstring."""
    if (page.course_id, page.season_id) != (
        notification.course_id,
        notification.season_id,
    ):
        return None
    kind = notification.type.strip().casefold()
    if kind == CONTENT:
        return link_title(page, notification.title)
    if kind == WEEK:
        start = week_date(notification.details)
        return None if start is None else link_week(page, start)
    return None


@dataclass(frozen=True)
class LinkedNotifications:
    """The result of `link_notifications`."""

    links: tuple[Link | None, ...]
    """One per notification, in the order given; None for an unlinked one."""
    errors: tuple[str, ...]
    """The error text (`**Error `code`:** ...`) of each course page that
    couldn't be read, so its notifications stayed unlinked."""
    cached_age: timedelta | None
    """The oldest cached read used, for `compose`; None when all were fresh."""


async def link_notifications(
    user: UserContext, notifications: Sequence[Notification]
) -> LinkedNotifications:
    """Link each of `notifications` to its course page, reading each course page
    they need once (in order of first appearance) after the all-courses page.

    Nothing is read when no notification can link (only announcements, say).
    A course that isn't in the student's list, or that they dropped, isn't read:
    its notifications stay unlinked. Raises `ToolError` when the all-courses page
    can't be read (`read_all_courses`), and `auth_invalid` when the CMS rejects
    the password or the connection while reading a course page.
    """
    wanted = list(
        dict.fromkeys(
            (n.course_id, n.season_id) for n in notifications if needs_page(n)
        )
    )
    if not wanted:
        return LinkedNotifications((None,) * len(notifications), (), None)
    seasons = await read_all_courses(user)
    courses: dict[tuple[int, int], tuple[Course, Season]] = {
        (course.course_id, season.season_id): (course, season)
        for season in seasons.value
        for course in season.courses
    }
    pages: dict[tuple[int, int], CoursePage] = {}
    errors: list[str] = []
    ages: list[timedelta | None] = [seasons.age]
    for key in wanted:
        found = courses.get(key)
        if found is None or not found[0].active:
            continue
        course, season = found
        try:
            page = await read_course_page(user, course, season)
        except Exception as error:
            converted = cms_tool_error(error, course_not_found(course, season))
            if converted is None:
                raise
            if isinstance(error, CmsAuthError | ReconnectRequired):
                raise converted from None
            errors.append(str(converted))
            continue
        pages[key] = page.value
        ages.append(page.age)
    links = tuple(
        link_notification(n, pages[n.course_id, n.season_id])
        if (n.course_id, n.season_id) in pages
        else None
        for n in notifications
    )
    return LinkedNotifications(links, tuple(errors), oldest(ages))


def notification_line(notification: Notification, link: Link | None) -> Markdown:
    """One notification as a list item, linked when `link` is given:

    `- 2026-12-01 · **New Lab 5 manual** → Week 2026-11-30 → `contentId: 1234``

    An unlinked one ends with its `notificationId` instead, for `get_notification`.
    """
    title = " ".join(notification.title.split())
    if notification.type.strip().casefold() == CONTENT and not (
        title.casefold().startswith("new ")
    ):
        title = f"New {title}"
    posted = notification.posted_at.date().isoformat()
    line = f"- {posted} · **{escape_markdown(title)}**"
    if link is None:
        notification_id = inline_id("notificationId", notification.notification_id)
        return Markdown(f"{line} — {notification_id}")
    line += f" → Week {link.week.isoformat()}"
    if link.content_id is not None:
        line += f" → {inline_id('contentId', link.content_id)}"
    return Markdown(line)
