"""The texts GIU Alerts sends in Telegram (T115, P13).

Every message is plain text: the notifier sends it without `parse_mode`, so a
student's Telegram name (untrusted, from Telegram) can't format or link anything.
Category names come from `store.notifications.CATEGORY_LABELS`.
"""

from datetime import time

from giu_cms_mcp.store.notifications import (
    CATEGORY_LABELS,
    Category,
    NotificationSettings,
    NotifyState,
)

NEVER_ASKS = (
    "GIU Alerts never asks for your password or a code. If a message does, it isn't us."
)
"""Said in the welcome message and `/help` (T111 F4)."""

BACK_ON = "✅ Notifications are back on."
"""Sent to the linked chat when signing in again re-arms notifications that a
changed password stopped (T123, T111 F12)."""

LINK_EXPIRED = (
    "This link has expired or was already used. Ask your AI app for a new link, "
    'for example: "Notify me on Telegram".'
)
PRIVATE_ONLY = (
    "GIU Alerts can only be linked in a private chat. Open the link again and "
    "press Start in your own chat with the bot."
)
CHAT_TAKEN = (
    "This chat is already linked to another GIU MCP login. Send /unlink first, "
    "then open your link again."
)
RELINKED_ELSEWHERE = (
    "GIU Alerts was just linked to another Telegram account for your GIU MCP "
    "login, so notifications now go there. If this wasn't you, ask your AI app "
    "for a new Telegram link and open it here, or ask it to turn Telegram "
    "notifications off."
)
NOT_LINKED = (
    "This chat isn't linked. To get notifications, ask your AI app: "
    '"Notify me on Telegram", then open the link it gives you.'
)
HOW_TO_LINK = (
    "GIU Alerts sends you short messages when something changes on the GIU CMS "
    'or the student portal. To link this chat, ask your AI app: "Notify me on '
    'Telegram", or tick "Notify me on Telegram" when you sign in to GIU MCP. Then '
    "open the link you get and press Start."
)
STOPPED = (
    "🔕 Notifications are off, and the encrypted copy of your password was "
    "deleted. This chat stays linked: ask your AI app to turn them back on, or "
    "send /unlink to forget this chat."
)
UNLINKED = (
    "Telegram is unlinked and the encrypted copy of your password was deleted. "
    "GIU Alerts won't message this chat again."
)
UNKNOWN_COMMAND = "Send /status, /stop, /unlink or /help. Ask your AI app about GIU."


def _clock(value: time) -> str:
    return value.strftime("%H:%M")


def quiet_hours_text(settings: NotificationSettings) -> str:
    """Quiet hours are in `QUIET_HOURS_TIME_ZONE`, Africa/Cairo."""
    if settings.quiet_start is None or settings.quiet_end is None:
        return "Quiet hours: off."
    return (
        f"Quiet hours: {_clock(settings.quiet_start)}–{_clock(settings.quiet_end)} "
        "(Cairo time). Messages wait until they end."
    )


def categories_text(categories: tuple[str, ...]) -> str:
    known = [CATEGORY_LABELS[c] for c in Category if c in categories]
    if not known:
        return "No categories are on."
    return "You'll get:\n" + "\n".join(f"• {label}" for label in known)


def _state_line(state: NotifyState | None) -> str:
    if state is NotifyState.ON:
        return "Notifications are on."
    if state is NotifyState.AUTH_STOPPED:
        return (
            "Notifications are stopped because the university refused your saved "
            "password. Sign in to GIU MCP again to turn them back on."
        )
    return (
        "Notifications are off, so nothing will be sent. Ask your AI app to turn "
        'on Telegram notifications ("Notify me on Telegram").'
    )


def welcome(
    display_name: str | None,
    state: NotifyState | None,
    settings: NotificationSettings,
) -> str:
    """The reply to a successful `/start <code>`: who got linked and what is on."""
    who = f" ({display_name})" if display_name else ""
    parts = [
        f"✅ GIU Alerts is linked to this Telegram account{who}.",
        _state_line(state),
    ]
    if state is NotifyState.ON:
        parts += [categories_text(settings.categories), quiet_hours_text(settings)]
    parts += [
        (
            "Change this any time by asking your AI app. /stop turns notifications "
            "off, /unlink forgets this chat."
        ),
        NEVER_ASKS,
    ]
    return "\n\n".join(parts)


def status(
    display_name: str | None,
    state: NotifyState | None,
    settings: NotificationSettings | None,
) -> str:
    who = f" ({display_name})" if display_name else ""
    parts = [f"This chat is linked to GIU MCP{who}.", _state_line(state)]
    if state is NotifyState.ON and settings is not None:
        parts += [categories_text(settings.categories), quiet_hours_text(settings)]
    return "\n\n".join(parts)


def help_text(site_url: str | None) -> str:
    lines = [
        (
            "GIU Alerts sends short messages when something changes on the GIU CMS or "
            "the student portal."
        ),
        (
            "/status: what is on\n/stop: turn notifications off\n/unlink: forget this "
            "chat\n/help: this message"
        ),
        "Change categories or quiet hours by asking your AI app.",
        NEVER_ASKS,
    ]
    if site_url:
        lines.append(f"More: {site_url}/notifications/")
    return "\n\n".join(lines)


def expiry_warning_text(days: int) -> str:
    """P13 R34: the connection-expiry warning, 7 days and 1 day before."""
    span = "1 day" if days == 1 else f"{days} days"
    return (
        f"⌛ GIU MCP will disconnect in about {span} because you haven't used it. "
        "Ask your AI app anything about GIU before then to stay connected; "
        "Telegram notifications stop too if it disconnects."
    )
