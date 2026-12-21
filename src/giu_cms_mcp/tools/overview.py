"""`overview` (P03 R15, T048): what's new in the student's current courses, in one call.

It reads, one after another: the all-courses page (for the current season), each
active current course's page, the notifications feed and the home page's unseen
content, all through the per-user cache (T041). That is one request per course
plus three when nothing is cached. The result has four parts:

1. **Notifications** posted in the period, newest first, each linked to its
   course week and item where it can be (T046), at most `NOTIFICATION_LIMIT`.
2. **Unseen content**: the home page's unseen counts per course (T047), and the
   items the course pages mark unseen (`data-seen="no"`) in the period's weeks,
   with their week and `contentId`. An item that is also in the home page's
   latest list gets its date and teacher from there.
3. **Announcement changes** since the student last looked, with their diffs
   (T045, D10). Showing them marks them seen, as `get_announcements` does.
4. **Announcements**: each course's announcements block as is, and the week
   announcements of the period's weeks. The server doesn't look for deadlines in
   them; the AI reads the text (P03 Q1).

The period is the last `days` days up to today's date in UTC. CMS dates carry no
time zone, so a row is in the period when its date is on or after the first
day; nothing is dropped for being later than today. A week is in the period
when any of its seven days is.

A part that can't be read (a course page, the feed or the home page) shows its
error in its place and the rest is still returned. A rejected password or
connection fails the call, as does every read failing.
"""

from collections.abc import Awaitable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import TypeAdapter

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.session_pool import ReconnectRequired
from giu_cms_mcp.parsers.all_courses import Season
from giu_cms_mcp.parsers.announcements import announcements_markdown
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage, Week
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.home import (
    HOME_PATH,
    CourseUnseen,
    UnseenContent,
    UnseenItem,
    parse_unseen,
)
from giu_cms_mcp.parsers.notifications import Notification
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.announcements import SinceLastLooked
from giu_cms_mcp.store.cache import UNSEEN_KEY, UNSEEN_TTL
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.announcements import (
    changes_since_last_looked,
    changes_summary,
    course_heading,
)
from giu_cms_mcp.tools.course_arg import read_all_courses, season_title
from giu_cms_mcp.tools.courses import course_not_found, read_course_page
from giu_cms_mcp.tools.notification_links import (
    Link,
    link_notification,
    link_notifications,
    needs_page,
    normalise_title,
    notification_line,
)
from giu_cms_mcp.tools.notifications import (
    NOTIFICATIONS_NOT_FOUND,
    cached_notifications,
)
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_tool_error,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    oldest,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

DEFAULT_DAYS = 7
MAX_DAYS = 365
NOTIFICATION_LIMIT = 30
"""Notifications shown; the rest are left to `get_notifications`."""
UNSEEN_NOT_FOUND = "The CMS home page with your unseen content was not found."
_UNSEEN = TypeAdapter(UnseenContent)


def register(server: GiuServer) -> None:
    """Add the overview tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def overview(
        ctx: Context[ServerState, Any],
        days: int = DEFAULT_DAYS,
        refresh: bool = False,
    ) -> str:
        """What's new in the student's current courses over the last `days` days
        (default 7), in one call. Use it for "what's new this week?".

        Four parts, across all current courses:

        1. Notifications from the period, newest first, each linked to where
           it is: "New Lab 5 manual → Week 2026-11-30 → contentId: 1234".
           One that can't be linked ends with its notificationId instead.
        2. Unseen content: per course, how many items the student hasn't
           opened, and the unseen items of the period's weeks with their
           week and contentId.
        3. What changed in each course's announcements since the student last
           looked, as dated diffs. Showing them marks them seen.
        4. Each course's announcements as staff wrote them, and the week
           announcements of the period's weeks. Read them for upcoming quiz
           dates, deadlines and changes: the server doesn't pick them out.

        `days` is a whole number from 1 to 365. If one part can't be read,
        its error is shown in its place and the others are still returned.
        Pages are cached like get_course's and get_notifications'; a cached
        result says how old it is, and refresh: true reads the CMS again.
        """
        _check_days(days)
        user = user_context(ctx, refresh=refresh)
        since = today() - timedelta(days=days)
        seasons = await _read_seasons(user)
        season = _current(seasons.value)
        reads = [] if season is None else await _read_courses(user, season)
        failures = [ToolError(r.error) for r in reads if r.error is not None]
        ages = [seasons.age, *(r.age for r in reads)]

        feed = await _best_effort(cached_notifications(user), NOTIFICATIONS_NOT_FOUND)
        unseen = await _best_effort(read_unseen(user), UNSEEN_NOT_FOUND)
        if isinstance(feed, ToolError):
            failures.append(feed)
            notifications = _NotificationsPart((), error=str(feed))
        else:
            ages.append(feed.age)
            notifications = await _link(
                user, seasons.value, reads, feed.value, since=since
            )
            ages.append(notifications.cached_age)
        if isinstance(unseen, ToolError):
            failures.append(unseen)
        else:
            ages.append(unseen.age)

        if failures and len(failures) == len(reads) + 2:
            # Nothing could be read: fail the call, like a single read would.
            raise failures[0]
        return format_overview(
            days=days,
            since=since,
            season=season,
            reads=reads,
            notifications=notifications,
            unseen=unseen if isinstance(unseen, ToolError) else unseen.value,
            cached_age=oldest(ages),
        )


def today() -> date:
    """Today's date in UTC, the last day of the period."""
    return datetime.now(UTC).date()


def _check_days(days: int) -> None:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise tool_error(
            "not_found",
            f"days must be a whole number from 1 to {MAX_DAYS}, such as 7 for "
            "the last week.",
        )


async def read_unseen(user: UserContext) -> Cached[UnseenContent]:
    """The home page's unseen content, cached per user for `UNSEEN_TTL`.

    Raises the CMS's and the parser's errors as they are (`cms_tool_error`).
    """

    async def read() -> UnseenContent:
        response = await user.cms_get(HOME_PATH)
        response.raise_for_status()
        return parse_unseen(response.text)

    return await user.cached(UNSEEN_KEY, UNSEEN_TTL, _UNSEEN, read)


async def _best_effort[T](read: Awaitable[T], not_found: str) -> T | ToolError:
    """`read`'s result, or its CMS error as a `ToolError` to show inline. A
    rejected password or connection is raised: nothing else can be read."""
    try:
        return await read
    except Exception as error:
        converted = cms_tool_error(error, not_found)
        if converted is None:
            raise
        if isinstance(error, CmsAuthError | ReconnectRequired):
            raise converted from None
        return converted


async def _read_seasons(user: UserContext) -> Cached[list[Season]]:
    """The all-courses page, read again when the cached copy has no current
    season (a new season may have started since)."""
    seasons = await read_all_courses(user)
    if _current(seasons.value) is None and seasons.age is not None:
        seasons = await read_all_courses(user.refreshing())
    return seasons


def _current(seasons: Sequence[Season]) -> Season | None:
    current = [s for s in seasons if s.current]
    return max(current, key=lambda s: s.season_id) if current else None


@dataclass(frozen=True)
class _CourseRead:
    course: Course
    page: CoursePage | None
    error: str | None
    """The error text when the page couldn't be read."""
    changes: SinceLastLooked | None = None
    age: timedelta | None = None


async def _read_courses(user: UserContext, season: Season) -> list[_CourseRead]:
    """Each active course's page in `season`, one after another, and what changed
    in its announcements since the student last looked."""
    reads: list[_CourseRead] = []
    for course in (c for c in season.courses if c.active):
        page = await _best_effort(
            read_course_page(user, course, season), course_not_found(course, season)
        )
        if isinstance(page, ToolError):
            reads.append(_CourseRead(course, None, str(page)))
            continue
        changes = await user.announcement_changes(course.course_id, season.season_id)
        reads.append(_CourseRead(course, page.value, None, changes, page.age))
    return reads


@dataclass(frozen=True)
class _NotificationsPart:
    lines: tuple[Markdown, ...]
    total: int = 0
    """Notifications in the period, shown or not."""
    errors: tuple[str, ...] = ()
    error: str | None = None
    """The feed's error, when it couldn't be read."""
    cached_age: timedelta | None = None


async def _link(
    user: UserContext,
    seasons: Sequence[Season],
    reads: Sequence[_CourseRead],
    feed: Sequence[Notification],
    *,
    since: date,
) -> _NotificationsPart:
    """The period's notifications as lines, linked with the course pages already
    read; any other course page they need (a previous season's) is read too."""
    recent = [n for n in feed if n.posted_at.date() >= since]
    shown = recent[:NOTIFICATION_LIMIT]
    pages = {
        (r.page.course_id, r.page.season_id): r.page
        for r in reads
        if r.page is not None
    }
    tried = {(r.course.course_id, r.course.season_id) for r in reads}
    active = {
        (c.course_id, s.season_id) for s in seasons for c in s.courses if c.active
    }
    links: list[Link | None] = [None] * len(shown)
    rest: list[int] = []
    for index, n in enumerate(shown):
        key = (n.course_id, n.season_id)
        if key in pages:
            links[index] = link_notification(n, pages[key])
        elif needs_page(n) and key not in tried and key in active:
            rest.append(index)
    errors: tuple[str, ...] = ()
    cached_age = None
    if rest:
        linked = await link_notifications(user, [shown[i] for i in rest])
        for index, link in zip(rest, linked.links, strict=True):
            links[index] = link
        errors, cached_age = linked.errors, linked.cached_age
    lines = tuple(
        notification_line(n, link) for n, link in zip(shown, links, strict=True)
    )
    return _NotificationsPart(lines, len(recent), errors, cached_age=cached_age)


def format_overview(
    *,
    days: int,
    since: date,
    season: Season | None,
    reads: Sequence[_CourseRead],
    notifications: _NotificationsPart,
    unseen: UnseenContent | ToolError,
    cached_age: timedelta | None = None,
) -> str:
    """The four parts under one heading, in the order the module docstring gives."""
    period = "day" if days == 1 else f"{days} days"
    blocks: list[str] = [
        heading(f"Overview: the last {period} (since {since.isoformat()})"),
    ]
    if season is None:
        blocks.append(
            "_The CMS doesn't mark any of your seasons as current, so no course "
            "pages were read._"
        )
    else:
        blocks.append(Markdown(f"Current season: {season_title(season)}"))
    blocks += _notifications_part(notifications, since)
    blocks += _unseen_part(season, reads, unseen, since)
    blocks += _changes_part(season, reads)
    blocks += _announcements_part(season, reads, since)
    return compose(*blocks, cached_age=cached_age)


def _notifications_part(part: _NotificationsPart, since: date) -> list[str]:
    blocks: list[str] = [heading("Notifications", level=3)]
    if part.error is not None:
        return [*blocks, part.error]
    if not part.lines:
        blocks.append("_No notifications in this period._")
    else:
        blocks.append("\n".join(part.lines))
    if part.total > len(part.lines):
        more = tool_call(
            "get_notifications", since=since.isoformat(), offset=len(part.lines)
        )
        blocks.append(
            f"Showing the {len(part.lines)} newest of {part.total}. "
            f"For the rest: {code(more)}"
        )
    blocks += part.errors
    return blocks


def _unseen_part(
    season: Season | None,
    reads: Sequence[_CourseRead],
    unseen: UnseenContent | ToolError,
    since: date,
) -> list[str]:
    blocks: list[str] = [heading("Unseen content", level=3)]
    if isinstance(unseen, ToolError):
        blocks.append(str(unseen))
        home = UnseenContent(courses=(), latest=())
    else:
        home = unseen
    counts = {c.course_id: c for c in home.courses}
    latest: dict[int, list[UnseenItem]] = {}
    for item in home.latest:
        latest.setdefault(item.course_id, []).append(item)

    entries: list[str] = []
    for read in reads:
        entry = _course_unseen(
            course_heading(read.course),
            counts.get(read.course.course_id),
            read.page,
            latest.get(read.course.course_id, []),
            since,
            more_call=tool_call(
                "get_course", course=read.course.course_id, season=read.course.season_id
            ),
        )
        if entry:
            entries.append(entry)
    read_ids = {read.course.course_id for read in reads}
    others = dict.fromkeys(
        [c.course_id for c in home.courses] + [i.course_id for i in home.latest]
    )
    for course_id in others:
        if course_id in read_ids:
            continue
        items = latest.get(course_id, [])
        count = counts.get(course_id)
        entry = _course_unseen(
            _unseen_heading(count or items[0]),
            count,
            None,
            items,
            since,
            more_call=None,
        )
        if entry:
            entries.append(entry)
    if entries:
        blocks.append("\n".join(entries))
    elif not isinstance(unseen, ToolError):
        blocks.append("_Nothing unseen._")
    return blocks


def _course_unseen(
    name: Markdown,
    count: CourseUnseen | None,
    page: CoursePage | None,
    latest: Sequence[UnseenItem],
    since: date,
    *,
    more_call: str | None,
) -> str:
    """One course's unseen content as a list item with nested lines, or "" when
    there is nothing to show."""
    by_title = {normalise_title(i.title): i for i in latest}
    page_items = (
        [
            (week, item)
            for week in page.weeks
            for item in week.items
            if item.seen is False
        ]
        if page is not None
        else []
    )
    lines: list[str] = []
    matched: set[str] = set()
    earlier = 0
    for week, item in page_items:
        dated = by_title.get(normalise_title(item.title))
        if dated is not None:
            matched.add(normalise_title(item.title))
        in_period = _in_period(week, since) or (
            dated is not None and dated.posted_at.date() >= since
        )
        if in_period:
            lines.append(_item_line(week, item, dated))
        else:
            earlier += 1
    for dated in latest:
        key = normalise_title(dated.title)
        if key not in matched and dated.posted_at.date() >= since:
            lines.append(_home_line(dated))
    if earlier:
        more = f": {code(more_call)}" if more_call is not None else ""
        lines.append(f"  - {earlier} more unseen in earlier weeks{more}")
    if not lines and (count is None or count.unseen == 0):
        return ""
    head = f"- **{name}**"
    if count is not None:
        head += f": {count.unseen} of {count.total} unseen"
        if not lines and more_call is not None:
            head += f", none from this period. See {code(more_call)}"
    return "\n".join([head, *lines])


def _in_period(week: Week, since: date) -> bool:
    return week.start + timedelta(days=6) >= since


def _item_line(week: Week, item: ContentItem, dated: UnseenItem | None) -> str:
    """`  - 2026-12-14 · **Lab 5 manual** (Lab manual, dr.example) → Week
    2026-11-30 → `contentId: 1234``; without the date and teacher when the home
    page's latest list doesn't have the item."""
    details = [part for part in (item.type.strip(),) if part]
    posted = ""
    if dated is not None:
        posted = f"{dated.posted_at.date().isoformat()} · "
        if dated.teacher.strip():
            details.append(dated.teacher.strip())
    shown = f" ({escape_markdown(', '.join(details))})" if details else ""
    return (
        f"  - {posted}**{escape_markdown(item.title)}**{shown} → Week "
        f"{week.start.isoformat()} → {inline_id('contentId', item.content_id)}"
    )


def _home_line(item: UnseenItem) -> str:
    """An item from the home page's latest list that no course page read has:
    `  - 2026-12-14 · **Lab 5 manual** (Lab manual, dr.example)`."""
    details = [part.strip() for part in (item.type, item.teacher) if part.strip()]
    shown = f" ({escape_markdown(', '.join(details))})" if details else ""
    posted = item.posted_at.date().isoformat()
    return f"  - {posted} · **{escape_markdown(item.title)}**{shown}"


def _unseen_heading(course: CourseUnseen | UnseenItem) -> Markdown:
    parts = [part for part in (course.course_code, course.course_name) if part.strip()]
    name = escape_markdown(" \N{EN DASH} ".join(parts) or "Course")
    return Markdown(f"{name} ({inline_id('courseId', course.course_id)})")


def _changes_part(season: Season | None, reads: Sequence[_CourseRead]) -> list[str]:
    blocks: list[str] = [heading("Announcement changes", level=3)]
    if season is None or not reads:
        return [*blocks, "_No current courses._"]
    summary = changes_summary(
        [(read.course, read.changes) for read in reads if read.page is not None]
    )
    if not summary:
        summary = Markdown(
            "_No change history is available for these courses._"
            if any(read.page is not None for read in reads)
            else "_No course page could be read._"
        )
    blocks.append(summary)
    for read in reads:
        if read.changes is not None and read.changes.changes:
            blocks += [
                heading(course_heading(read.course), level=4),
                changes_since_last_looked(read.changes),
            ]
    return blocks


def _announcements_part(
    season: Season | None, reads: Sequence[_CourseRead], since: date
) -> list[str]:
    blocks: list[str] = [heading("Announcements", level=3)]
    if season is None or not reads:
        return [*blocks, "_No current courses._"]
    for read in reads:
        blocks.append(heading(course_heading(read.course), level=4))
        if read.page is None:
            blocks.append(read.error or "")
            continue
        blocks.append(announcements_markdown(read.page.announcements_html, min_level=5))
        blocks += [
            f"**Week {week.start.isoformat()} announcement:** "
            f"{escape_markdown(week.announcement)}"
            for week in read.page.weeks
            if _in_period(week, since) and week.announcement.strip()
        ]
    return blocks
