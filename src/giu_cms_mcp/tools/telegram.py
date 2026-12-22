"""`telegram_link`, `get_notification_settings` and `set_notification_settings`
(P13 R1-R7, T115).

Telegram notifications from GIU Alerts. These are the only tools that change
anything, and only GIU MCP's own notification settings: never the CMS or the
student portal (`tools.annotations.SETTINGS_ONLY`). They are always registered;
on a server without notifications (`NOTIFICATIONS_ENABLED` off) they answer that
notifications aren't available.

`telegram_link` gives the student the risk (P13 R2) and a single-use link that
works for 30 minutes. Unlinking happens only in Telegram (`/unlink`), so the
student sees it; `set_notification_settings(turn_off=true)` deletes the copy and
keeps the chat linked, like `/stop`.
"""

import re
from collections.abc import Mapping
from datetime import datetime, time
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import Context

from giu_cms_mcp.auth.telegram_link import (
    LinkOffer,
    LinkRefusal,
    NotificationsError,
    NotificationsView,
    QuietHours,
    TelegramNotifications,
)
from giu_cms_mcp.server import GiuServer, ServerState
from giu_cms_mcp.store.notifications import (
    CATEGORY_LABELS,
    GRADE_CATEGORIES,
    QUIET_HOURS_TIME_ZONE,
    Category,
    NotifyState,
)
from giu_cms_mcp.tools.annotations import (
    READ_ONLY_LOCAL,
    SETTINGS_ONLY,
    SETTINGS_ONLY_REPEATABLE,
)
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    code,
    compose,
    escape_markdown,
    heading,
    table,
    tool_call,
    tool_error,
)

UNAVAILABLE = "Telegram notifications aren't available on this server yet."
LINK_RISK = (
    "GIU MCP will check the CMS and the student portal for you and send short "
    "messages from GIU Alerts on Telegram. To check while your AI app is closed, it "
    "keeps a second encrypted copy of your password. If our notifications service "
    "were broken into, that copy could log in as you, grades included, until you "
    "change your password. Telegram can read the messages; they never contain a "
    "grade or your password. GIU Alerts never asks for your password or a code. "
    "Turn it off any time with /stop."
)
"""P13 R2, the same words as the sign-in page's `telegram_notify_hint`."""

_CAIRO = ZoneInfo(QUIET_HOURS_TIME_ZONE)
_QUIET = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*[-\u2013\u2014]\s*(\d{1,2}):(\d{2})\s*$")
_TITLE = "Telegram notifications"


def register(server: GiuServer) -> None:
    """Add the three Telegram notification tools to `server`."""

    @server.tool(annotations=SETTINGS_ONLY)
    async def telegram_link(ctx: Context[ServerState, Any]) -> str:
        """Turn on Telegram notifications from GIU Alerts (@mcpuni_bot): short
        messages when something new appears on the CMS or the student portal,
        sent even while the AI app is closed. Call it only when the student asks
        for Telegram notifications.

        The reply explains the risk (GIU MCP keeps a second encrypted copy of the
        student's password) and gives a link that works once, for 30 minutes:
        show the student the whole reply, including the risk and the link, and
        tell them to open it and press Start in Telegram. The link is a secret
        until used: never repeat it elsewhere. If notifications are already on,
        the link moves them to another Telegram account.

        This changes only GIU MCP's own notification settings, never anything in
        the student's CMS or portal account.
        """
        service, user_id = _service(ctx)
        source = ctx.request_context.lifespan_context.credentials
        if source is None:
            raise tool_error("unsupported", UNAVAILABLE)
        with cms_errors("Your GIU MCP account wasn't found."):
            result = await service.start_link(
                UUID(user_id), lambda: source.credentials(user_id)
            )
        return format_link(result)

    @server.tool(annotations=READ_ONLY_LOCAL)
    async def get_notification_settings(ctx: Context[ServerState, Any]) -> str:
        """Show the student's Telegram notifications: whether they are on, the
        linked Telegram account, which categories are on, and the quiet hours
        (Cairo time). Change them with set_notification_settings; turn them on
        with telegram_link."""
        service, user_id = _service(ctx)
        view = await service.view(UUID(user_id))
        if view is None:
            raise _reconnect()
        return format_settings(view)

    @server.tool(annotations=SETTINGS_ONLY_REPEATABLE)
    async def set_notification_settings(
        ctx: Context[ServerState, Any],
        categories: dict[str, bool] | None = None,
        quiet_hours: str | None = None,
        turn_off: bool = False,
    ) -> str:
        """Change the student's Telegram notifications. Only what is passed
        changes; settings can be changed before Telegram is linked.

        `categories` turns categories on (true) or off (false), for example
        {"cms_content": true, "exam_seats": false}. The categories are
        cms_content (new CMS content and announcements), announcement_changes
        (edited announcements), attendance_warnings, exam_seats, and, only with
        grade access, midterms, transcript and course_grades.
        `quiet_hours` is "HH:MM-HH:MM" in Cairo time, for example "23:00-07:00",
        or "off": messages that would arrive in quiet hours wait until they end.
        `turn_off: true` turns notifications off and deletes the encrypted copy
        of the password; Telegram stays linked (to forget the chat, the student
        sends /unlink to GIU Alerts in Telegram). Turn them on again with
        telegram_link.

        This changes only GIU MCP's own notification settings, never anything in
        the student's CMS or portal account.
        """
        wanted = parse_categories(categories)
        quiet = parse_quiet_hours(quiet_hours)
        if not wanted and quiet is None and not turn_off:
            raise tool_error(
                "not_found",
                "Nothing to change: pass categories, quiet_hours or turn_off.",
            )
        service, user_id = _service(ctx)
        uid = UUID(user_id)
        view: NotificationsView | None = None
        if wanted or quiet is not None:
            try:
                view = await service.update_settings(
                    uid, categories=wanted, quiet_hours=quiet
                )
            except NotificationsError as error:
                raise tool_error("not_found", str(error)) from None
        note = ""
        if turn_off:
            stopped = await service.turn_off(uid)
            note = (
                "Notifications are now off and the encrypted copy of the password "
                "was deleted."
                if stopped
                else "Notifications were already off."
            )
            view = await service.view(uid)
        if view is None:
            raise _reconnect()
        return format_settings(view, note=note)


def _service(ctx: Context[ServerState, Any]) -> tuple[TelegramNotifications, str]:
    state = ctx.request_context.lifespan_context
    if state.notifications is None:
        raise tool_error("unsupported", UNAVAILABLE)
    return state.notifications, state.resolve_user_id(ctx)


def _reconnect() -> Exception:
    return tool_error(
        "auth_invalid",
        "This connection is no longer valid. Reconnect the connector and sign in "
        "again to continue.",
    )


def parse_categories(value: Mapping[str, bool] | None) -> dict[Category, bool]:
    """`categories` with each name read leniently ("Exam seats", "exam-seats").
    An unknown name is a `not_found` error listing the names."""
    if not value:
        return {}
    known = {c.value: c for c in Category}
    parsed: dict[Category, bool] = {}
    for name, on in value.items():
        key = "_".join(name.replace("-", " ").split()).casefold()
        category = known.get(key)
        if category is None or not isinstance(on, bool):
            names = ", ".join(c.value for c in Category)
            raise tool_error(
                "not_found",
                f"categories maps a category to true or false. The categories are: "
                f"{names}.",
            )
        parsed[category] = on
    return parsed


def parse_quiet_hours(value: str | None) -> QuietHours | None:
    """`"off"`, or `"HH:MM-HH:MM"` as two times. A start equal to the end is
    refused: it would mean always quiet or never."""
    if value is None:
        return None
    if value.strip().casefold() == "off":
        return "off"
    match = _QUIET.match(value)
    if match is not None:
        h1, m1, h2, m2 = (int(part) for part in match.groups())
        if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60 and (h1, m1) != (h2, m2):
            return time(h1, m1), time(h2, m2)
    raise tool_error(
        "not_found",
        'quiet_hours is "HH:MM-HH:MM" in Cairo time with a different start and end, '
        'for example "23:00-07:00", or "off".',
    )


def format_link(result: LinkOffer | LinkRefusal) -> str:
    """The reply of `telegram_link`."""
    if result is LinkRefusal.AUTH_STOPPED:
        raise tool_error(
            "auth_invalid",
            "Telegram notifications stopped because the university refused the "
            "saved password. Reconnect the connector and sign in again with the "
            "current password; that turns them back on.",
        )
    if result is LinkRefusal.UNKNOWN_USER:
        raise _reconnect()
    if result is LinkRefusal.TRY_AGAIN:
        raise tool_error(
            "rate_limited",
            "Notifications changed while the link was being made. Try again shortly.",
        )
    assert isinstance(result, LinkOffer)
    until = _cairo_clock(result.expires_at)
    if result.relink:
        intro = (
            "Telegram notifications are already on. Opening this link in another "
            "Telegram account moves them there, and GIU Alerts tells the old chat."
        )
    else:
        intro = LINK_RISK
    return compose(
        heading(_TITLE),
        intro,
        Markdown(
            f"**Open this link and press Start:** [Open GIU Alerts]({result.url})"
        ),
        Markdown(
            f"The link works once, until {until} Cairo time (30 minutes), and links "
            "whichever Telegram account opens it first: don't share it. Check with "
            f"{code(tool_call('get_notification_settings'))} after pressing Start."
        ),
    )


def format_settings(view: NotificationsView, *, note: str = "") -> str:
    """The reply of `get_notification_settings` and `set_notification_settings`."""
    on = set(view.settings.categories)
    rows: list[list[str | int]] = []
    for category in Category:
        if category in GRADE_CATEGORIES and not view.grade_access:
            status = "needs grade access"
        else:
            status = "on" if category.value in on else "off"
        rows.append([CATEGORY_LABELS[category], code(category.value), status])
    quiet = view.settings
    if quiet.quiet_start is None or quiet.quiet_end is None:
        quiet_line = "Quiet hours: off."
    else:
        quiet_line = (
            f"Quiet hours: {quiet.quiet_start:%H:%M}\N{EN DASH}{quiet.quiet_end:%H:%M} "
            "Cairo time; messages wait until they end."
        )
    return compose(
        heading(_TITLE),
        note,
        Markdown(f"**Status:** {_state_text(view.state)}"),
        _link_line(view),
        table(["Category", "Name", "Status"], rows),
        quiet_line,
    )


def _state_text(state: NotifyState | None) -> str:
    call = code(tool_call("telegram_link"))
    if state is NotifyState.ON:
        return "on."
    if state is NotifyState.PENDING:
        return (
            "waiting for the student to press Start in Telegram. The link works "
            f"for 30 minutes; {call} gives a new one."
        )
    if state is NotifyState.AUTH_STOPPED:
        return (
            "stopped, because the university refused the saved password. Reconnect "
            "the connector and sign in again to turn them back on."
        )
    return f"off. {call} turns them on."


def _link_line(view: NotificationsView) -> Markdown:
    link = view.link
    if link is None:
        return Markdown("**Telegram:** not linked.")
    name = (
        f" **{escape_markdown(link.display_name)}**"
        if link.display_name
        else " an account"
    )
    return Markdown(
        f"**Telegram:** linked to{name} since {_cairo_date(link.linked_at)}. To forget "
        "this chat, send /unlink to GIU Alerts in Telegram."
    )


def _cairo_clock(moment: datetime) -> str:
    return moment.astimezone(_CAIRO).strftime("%H:%M")


def _cairo_date(moment: datetime) -> str:
    return moment.astimezone(_CAIRO).strftime("%Y-%m-%d")
