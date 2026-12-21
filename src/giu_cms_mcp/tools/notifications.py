"""`get_notifications` (P03 R11) and `get_notification` (P03 R12).

`get_notifications` reads the feed page once (every row is in its HTML, newest
first) and filters and chunks it here. With a `course`, it first resolves it
like `get_course` (one all-courses request) and keeps the rows with that
courseId. `since` keeps rows on or after a date, `type` the rows of one type.
`limit` rows are shown (default 20), from `offset` on; the footer gives the
copy-ready call for the next chunk (docs/engineering/design-system.md#chunking).

`get_notification` GETs one notification's detail page,
`NotificationStn.aspx?id=`, directly: never the feed's "View" postback. The
CMS shows an unknown ID as its error page, which becomes `not_found`.

Both read through the per-user cache (T041): the feed for 10 minutes, so the
next chunks of a listing come from the same copy, and a notification's detail
for 24 hours. A result served from the cache ends with how old it is;
`refresh: true` reads the CMS again. The next-chunk call leaves `refresh` out.

The feed and a notification's detail read from the CMS are added to the caller's
full-text index (T043).
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.announcements import NO_ANNOUNCEMENTS, announcements_markdown
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.notification import PAGE as NOTIFICATION_PAGE
from giu_cms_mcp.parsers.notification import (
    NotificationDetail,
    notification_path,
    parse_notification,
)
from giu_cms_mcp.parsers.notifications import (
    NOTIFICATIONS_PATH,
    Notification,
    parse_notifications,
)
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.cache import (
    NOTIFICATION_TTL,
    NOTIFICATIONS_KEY,
    NOTIFICATIONS_TTL,
    notification_key,
)
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import ResolvedCourse, resolve_course
from giu_cms_mcp.tools.courses import course_name
from giu_cms_mcp.tools.output import (
    Argument,
    Markdown,
    chunk_footer,
    cms_errors,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    table,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

DEFAULT_LIMIT = 20
NOTIFICATIONS_NOT_FOUND = "The CMS notifications page was not found."
_HEADERS = ["Date", "Type", "Title", "Course", "Posted by", "notificationId"]
_FEED = TypeAdapter(list[Notification])
_DETAIL = TypeAdapter(NotificationDetail)


def register(server: GiuServer) -> None:
    """Add the notifications tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_notifications(
        ctx: Context[ServerState, Any],
        course: str | int | None = None,
        since: str | None = None,
        type: str | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
        refresh: bool = False,
    ) -> str:
        """List the student's CMS notifications, newest first, as a table.

        Each row has its date and time (as the CMS shows them), type, title,
        course (with courseId and seasonId), who posted it and its
        notificationId. Types are as the CMS names them, such as "Content"
        (new material), "Week" (a new week) and "Announcement" (an
        announcement was added or changed).

        Filters, all optional and combined: `course` is a course code
        ("CSEN 401"), part of its name or its courseId (if several courses
        match, the reply lists them: ask the student which one, then call
        again with its courseId); `since` is a date, YYYY-MM-DD, keeping
        notifications from that day on; `type` keeps one type, such as
        "Announcement" (any letter case).

        `limit` rows are shown (default 20), skipping the first `offset`
        matching rows. When more rows match, the last line gives the exact
        call for the next ones; copy it as is. The feed is cached for 10
        minutes; a cached result says how old it is, and refresh: true reads
        the CMS again.
        """
        wanted_since = _since(since)
        wanted_type = _type(type)
        _check_chunk(limit, offset)
        user = user_context(ctx, refresh=refresh)
        resolved = None if course is None else await resolve_course(user, course)
        feed = await read_notifications(user)
        return format_notifications(
            feed.value,
            course=resolved,
            since=wanted_since,
            type=wanted_type,
            limit=limit,
            offset=offset,
            cached_age=feed.age,
        )

    @server.tool(annotations=READ_ONLY)
    async def get_notification(
        ctx: Context[ServerState, Any], id: int, refresh: bool = False
    ) -> str:
        """Show one CMS notification in full: title, summary, flag and details.

        `id` is the notification's notificationId, as `get_notifications`
        shows it (`notificationId: 50123` means id=50123). The summary is the
        notification's type as the CMS names it, such as "Announcement"; the
        flag is how the CMS marks it, such as "Normal". The details are
        converted to Markdown as-is, with their links and tables.

        Reading a notification doesn't mark it as seen on the CMS. A
        notification is cached for 24 hours; a cached result says how old it
        is, and refresh: true reads the CMS again.
        """
        if isinstance(id, bool) or not isinstance(id, int) or id < 1:
            raise tool_error(
                "not_found",
                "id must be a notificationId, a whole number 1 or more. Call "
                f"{code(tool_call('get_notifications'))} to see your notifications "
                "with their notificationId.",
            )
        user = user_context(ctx, refresh=refresh)
        detail = await read_notification(user, id)
        return format_notification(detail.value, cached_age=detail.age)


async def read_notifications(user: UserContext) -> Cached[list[Notification]]:
    """The notifications feed, newest first, cached per user for `NOTIFICATIONS_TTL`.

    Raises `ToolError` for CMS errors (`cms_errors`).
    """
    with cms_errors(NOTIFICATIONS_NOT_FOUND):
        return await cached_notifications(user)


async def cached_notifications(user: UserContext) -> Cached[list[Notification]]:
    """`read_notifications`, raising the CMS's errors as they are, for a caller
    that shows them inside its result (`cms_tool_error`)."""

    async def read() -> list[Notification]:
        response = await user.cms_get(NOTIFICATIONS_PATH)
        response.raise_for_status()
        feed = parse_notifications(response.text)
        await user.index_notifications(feed)
        return feed

    return await user.cached(NOTIFICATIONS_KEY, NOTIFICATIONS_TTL, _FEED, read)


async def read_notification(
    user: UserContext, notification_id: int
) -> Cached[NotificationDetail]:
    """One notification's detail page, cached per user for `NOTIFICATION_TTL`.

    Raises `ToolError` for CMS errors (`cms_errors`); an unknown ID is `not_found`.
    """

    async def read() -> NotificationDetail:
        with cms_errors(_notification_not_found(notification_id)):
            response = await user.cms_get(notification_path(notification_id))
            response.raise_for_status()
            detail = parse_notification(response.text)
            if detail.notification_id != notification_id:
                raise LayoutChanged(NOTIFICATION_PAGE)
        await user.index_notification(detail)
        return detail

    key = notification_key(notification_id)
    return await user.cached(key, NOTIFICATION_TTL, _DETAIL, read)


def _notification_not_found(notification_id: int) -> str:
    return (
        f"No notification with {inline_id('notificationId', notification_id)} was "
        f"found. Call {code(tool_call('get_notifications'))} to see your "
        "notifications with their notificationId."
    )


def format_notification(
    detail: NotificationDetail, *, cached_age: timedelta | None = None
) -> str:
    """One notification's detail page as Markdown; see `get_notification`."""
    facts = [
        f"- Summary: {escape_markdown(detail.summary)}" if detail.summary else "",
        f"- Flag: {escape_markdown(detail.flag)}" if detail.flag else "",
        f"- {inline_id('notificationId', detail.notification_id)}",
    ]
    details = announcements_markdown(detail.details_html, min_level=4)
    if details == NO_ANNOUNCEMENTS:
        details = Markdown("_No details._")
    return compose(
        heading(detail.title),
        "\n".join(line for line in facts if line),
        heading("Details", level=3),
        details,
        cached_age=cached_age,
    )


def _since(value: str | None) -> date | None:
    if value is None:
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text)
    except ValueError:
        pass
    raise tool_error(
        "not_found", "since must be a date written YYYY-MM-DD, such as 2026-12-01."
    )


def _type(value: str | None) -> str | None:
    if value is None:
        return None
    words = " ".join(value.split())
    if not words:
        raise tool_error(
            "not_found",
            'type must be a notification type, such as "Announcement", "Content" '
            'or "Week", or left out for every type.',
        )
    return words


def _check_chunk(limit: int, offset: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise tool_error(
            "not_found",
            f"limit must be a whole number of rows, 1 or more (default {DEFAULT_LIMIT}).",
        )
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise tool_error(
            "not_found", "offset must be a whole number of rows to skip, 0 or more."
        )


def format_notifications(
    feed: Sequence[Notification],
    *,
    course: ResolvedCourse | None = None,
    since: date | None = None,
    type: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    cached_age: timedelta | None = None,
) -> str:
    """The chunk of `feed` the filters select, with its footer; see `get_notifications`."""
    title = heading("Notifications, newest first")
    if not feed:
        return compose(title, "No notifications in your feed.", cached_age=cached_age)
    rows = [
        n
        for n in feed
        if (course is None or n.course_id == course.course.course_id)
        and (since is None or n.posted_at.date() >= since)
        and (type is None or n.type.casefold() == type.casefold())
    ]
    filters = _filters_line(course, since, type)
    if not rows:
        return compose(title, filters, _nothing_matches(feed), cached_age=cached_age)
    if offset >= len(rows):
        raise tool_error(
            "not_found",
            f"offset {offset} is past the end: {len(rows)} notifications match. "
            f"Call {code(tool_call('get_notifications', **_arguments(course, since, type, limit, 0)))} "
            "to start from the newest.",
        )
    shown = rows[offset : offset + limit]
    last = offset + len(shown)
    next_call = None
    if last < len(rows):
        next_call = tool_call(
            "get_notifications", **_arguments(course, since, type, limit, last)
        )
    footer = chunk_footer(
        unit="notifications",
        first=offset + 1,
        last=last,
        total=len(rows),
        next_call=next_call,
        end="End of notifications.",
    )
    return compose(
        title,
        filters,
        table(_HEADERS, [_row(n) for n in shown]),
        cached_age=cached_age,
        footer=footer,
    )


def _row(n: Notification) -> list[str | int]:
    course = Markdown(
        f"{escape_markdown(_course_text(n))} ({inline_id('courseId', n.course_id)}, "
        f"{inline_id('seasonId', n.season_id)})"
    )
    return [
        n.posted_at.strftime("%Y-%m-%d %H:%M"),
        n.type,
        n.title,
        course,
        n.poster,
        inline_id("notificationId", n.notification_id),
    ]


def _course_text(n: Notification) -> str:
    return " \N{EN DASH} ".join(p for p in (n.course_code, n.course_name) if p.strip())


def _filters_line(
    course: ResolvedCourse | None, since: date | None, type: str | None
) -> str:
    parts = []
    if course is not None:
        found = course.course
        parts.append(
            f"course {course_name(found)} ({inline_id('courseId', found.course_id)})"
        )
    if since is not None:
        parts.append(f"since {since.isoformat()}")
    if type is not None:
        parts.append(f"type {escape_markdown(type)}")
    if not parts:
        return ""
    return f"_Filtered by {', '.join(parts)}._"


def _nothing_matches(feed: Sequence[Notification]) -> str:
    oldest = min(n.posted_at for n in feed).date().isoformat()
    newest = max(n.posted_at for n in feed).date().isoformat()
    types = ", ".join(escape_markdown(t) for t in sorted({n.type for n in feed}))
    return (
        f"No notifications match these filters. Your feed has {len(feed)} "
        f"notifications from {oldest} to {newest}, of types: {types}."
    )


def _arguments(
    course: ResolvedCourse | None,
    since: date | None,
    type: str | None,
    limit: int,
    offset: int,
) -> dict[str, Argument]:
    arguments: dict[str, Argument] = {}
    if course is not None:
        arguments["course"] = course.course.course_id
    if since is not None:
        arguments["since"] = since.isoformat()
    if type is not None:
        arguments["type"] = type
    if limit != DEFAULT_LIMIT:
        arguments["limit"] = limit
    if offset:
        arguments["offset"] = offset
    return arguments
