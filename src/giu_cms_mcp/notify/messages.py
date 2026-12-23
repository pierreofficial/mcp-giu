"""The texts GIU Alerts sends in Telegram (T115, T117, P13).

Every message is plain text: the notifier sends it without `parse_mode`, so a
student's Telegram name (untrusted, from Telegram) can't format or link anything.
Category names come from `store.notifications.CATEGORY_LABELS`.

The bot's replies (T115) are fixed texts. What a check found (T117-T121) goes
through a template with named `{slots}`. Slot values are course and item names
only: P13 R16 forbids any grade value, percentage, GPA or rank, and any password,
hash, token or username, so no template may have a slot for one
(`FORBIDDEN_SLOT_WORDS`, checked at import and by a test). Messages are English and
short (R17). The checks (T118-T121) add their templates here. The one exception
is an edited announcement (T119, R10): it carries a short excerpt of what the
course's announcements now say, which the owner chose (P13 decisions, 2026-12-22).

Grade values (T136): a student who sends `/grades on` gets their new midterm and
course grades in the message. The value never goes through a template slot, so
the slot guard still holds for every template: `with_grade_value` adds it after
the rendered message as a Telegram spoiler, only for `GRADE_VALUE_CATEGORIES`.
With the setting off (the default), those messages end with `GRADE_VALUES_HINT`.
"""

import re
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

from giu_cms_mcp.notify.telegram import Entities, TextEntity, utf16_len
from giu_cms_mcp.store.notifications import (
    CATEGORY_LABELS,
    QUIET_HOURS_TIME_ZONE,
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
UNKNOWN_COMMAND = (
    "Send /status, /grades, /stop, /unlink or /help. Ask your AI app about GIU."
)

# /grades (T136)

GRADES_ON = (
    "✅ Your new midterm and course grades will now show in these messages, "
    "hidden until you tap them. Send /grades off to stop."
)
GRADES_OFF = (
    "Done. Grade messages will now say only that a grade is out. Send /grades on "
    "to see your grades here again."
)
GRADES_NEED_ACCESS = (
    "GIU Alerts can only show your grades if GIU MCP may read them. Sign in to GIU "
    'MCP again and tick "Let my assistant read my grades", then send /grades on.'
)
GRADES_USAGE = (
    "Send /grades on to see your new midterm and course grades right here, or "
    "/grades off to get only a message that a grade is out."
)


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


def grades_text(settings: NotificationSettings, *, grade_access: bool) -> str:
    """The `/status` line about grades in the messages (T136)."""
    if settings.show_grade_values and grade_access:
        return (
            "Grades: shown in the messages, hidden until you tap them. Send "
            "/grades off to stop."
        )
    return (
        "Grades: the messages say only that a grade is out. Send /grades on to see "
        "your grades right here."
    )


def _grade_values_on(settings: NotificationSettings) -> bool:
    """Whether a category that can show grade values is on."""
    return any(c in settings.categories for c in GRADE_VALUE_CATEGORIES)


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
        if _grade_values_on(settings):
            # Grade categories are only on with grade access (P13 R6).
            parts.append(grades_text(settings, grade_access=True))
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
    *,
    grade_access: bool = False,
) -> str:
    who = f" ({display_name})" if display_name else ""
    parts = [f"This chat is linked to GIU MCP{who}.", _state_line(state)]
    if state is NotifyState.ON and settings is not None:
        parts += [categories_text(settings.categories), quiet_hours_text(settings)]
        if grade_access and _grade_values_on(settings):
            parts.append(grades_text(settings, grade_access=True))
    return "\n\n".join(parts)


def help_text(site_url: str | None) -> str:
    lines = [
        (
            "GIU Alerts sends short messages when something changes on the GIU CMS or "
            "the student portal."
        ),
        (
            "/status: what is on\n/grades on: see your grades in the messages\n"
            "/grades off: get only a message that a grade is out\n/stop: turn "
            "notifications off\n/unlink: forget this chat\n/help: this message"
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


PASSWORD_STOPPED = (
    "🔒 Your GIU password stopped working (it probably expired). Change it from a "
    "university PC, then reconnect GIU MCP in your AI app."
)
"""P13 R22, R23: the level 1 alert, sent once per stop after a 401 (T122)."""

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def password_expiry_warning(days: int, expires_at: datetime) -> str:
    """P13 R26: the level 2 warning, 7, 3 and 1 days before the estimated expiry
    (T123); the date is the Cairo day, e.g. "around 21 Jan"."""
    span = "1 day" if days == 1 else f"{days} days"
    local = expires_at.astimezone(ZoneInfo(QUIET_HOURS_TIME_ZONE))
    return (
        f"⏳ Your GIU password probably expires in about {span} (around "
        f"{local.day} {_MONTHS[local.month - 1]}). Change it from a university PC "
        "before then."
    )


# What a check found (T117): templates with named slots.

MAX_SLOT_CHARS = 80
"""A slot value longer than this is cut, so one odd course name can't flood a chat."""
MAX_MESSAGE_CHARS = 1000
SUMMARY_THRESHOLD = 5
"""P13 R19: more than this many new items from one check go as one summary."""
SUMMARY_NAMES = 3
"""How many course names a summary lists before "and N more"."""

FORBIDDEN_SLOT_WORDS = (
    "grade",
    "mark",
    "score",
    "percent",
    "gpa",
    "rank",
    "point",
    "password",
    "hash",
    "token",
    "username",
    "user",
    "code",
)
"""A slot whose name holds one of these could carry what P13 R16 forbids."""


@dataclass(frozen=True)
class Template:
    name: str
    text: str

    @property
    def slots(self) -> frozenset[str]:
        return frozenset(
            field for _, field, _, _ in string.Formatter().parse(self.text) if field
        )


def _templates(*templates: Template) -> Mapping[str, Template]:
    found = {template.name: template for template in templates}
    for template in templates:
        for slot in template.slots:
            if any(word in slot.lower() for word in FORBIDDEN_SLOT_WORDS):
                raise ValueError(f"Template {template.name} has a forbidden slot.")
    return found


TEMPLATES = _templates(
    Template("new_item", "📢 New in {course}: {item}"),
    Template("summary", "📢 {count} new items in {courses}: {names}"),
    # T121 (P13 R13-R16): grades say only that something is out, never a value.
    Template("midterm_out", "📝 {course}: midterm grade is out"),
    Template("course_grade_new", "📝 {course}: new grade: {item}"),
    Template("course_grade_out", "📝 {course}: a new grade is out"),
    Template("transcript_updated", "🎓 Your transcript was updated."),
    Template(
        "transcript_locked",
        "🔒 Your transcript is locked until you finish {evaluations}",
    ),
    # T120 (P13 R11, R12)
    Template(
        "attendance_warning",
        "⚠️ {course}: new attendance warning (level {level}). Level 3 means the "
        "course is dropped; check with your faculty.",
    ),
    Template(
        "attendance_dropped",
        "⚠️ {course}: attendance warning level 3, so the course is dropped. Check "
        "with your faculty.",
    ),
    Template("exam_seat", "{course} {exam}, {date}, {time}, {hall}, seat {seat}"),
    # T118, P13 R9: one CMS feed row, e.g. "📢 CSEN 401: new content: Lab 6".
    Template("cms_feed_row", "📢 {course}: {kind}: {item}"),
    # T119, P13 R10: the first line; `announcement_changed` adds the excerpt.
    Template("announcement_changed", "✏️ {course}: announcement changed"),
    # T123, P13 R20: what changed while a 401 had stopped notifications.
    Template(
        "rearm_summary",
        "📢 While notifications were stopped: {count} updates in {courses}: {names}",
    ),
)


def render(name: str, **values: str | int) -> str:
    """Fill template `name`. Every slot must be given, and nothing else."""
    template = TEMPLATES[name]
    if set(values) != template.slots:
        raise ValueError(f"Template {name} needs exactly its slots.")
    clean = {key: _clean(value) for key, value in values.items()}
    text = template.text.format(**clean)
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[: MAX_MESSAGE_CHARS - 1] + "…"
    return text


def summary(courses: Sequence[str]) -> str:
    """One message for more than `SUMMARY_THRESHOLD` new items (P13 R19).

    `courses` has one entry per item; e.g. "📢 6 new items in 3 courses: Math,
    Physics and Databases".
    """
    return _summary("summary", courses)


def rearm_summary(courses: Sequence[str]) -> str:
    """One message for what changed while notifications were stopped (P13 R20,
    T123), e.g. "📢 While notifications were stopped: 4 updates in 2 courses:
    Math and Physics". Course names only, like `summary`."""
    return _summary("rearm_summary", courses)


def _summary(template: str, courses: Sequence[str]) -> str:
    distinct = list(dict.fromkeys(course for course in courses if course))
    shown = distinct[:SUMMARY_NAMES]
    count = len(distinct)
    where = f"{count} course{'s' if count != 1 else ''}"
    if not shown:
        where, names = "your courses", "open GIU to see them"
    elif len(distinct) > SUMMARY_NAMES:
        names = f"{', '.join(shown)} and {len(distinct) - SUMMARY_NAMES} more"
    elif len(shown) == 1:
        names = shown[0]
    else:
        names = f"{', '.join(shown[:-1])} and {shown[-1]}"
    return render(template, count=len(courses), courses=where, names=names)


def _clean(value: str | int) -> str:
    text = " ".join(str(value).split())
    if len(text) > MAX_SLOT_CHARS:
        text = text[: MAX_SLOT_CHARS - 1] + "…"
    return text


# Attendance warnings and exam seats (T120, P13 R11 and R12)

EXAM_SEATS_HEADER = "🪑 Exam seats:"
DROPPED_LEVEL = 3
"""`AbsenceLevel` 3: dropped from the course (T091)."""


def attendance_warning(course: str, level: int) -> str:
    """R11: "⚠️ MATH 203: new attendance warning (level 2). ..." for a new
    warning or a higher level."""
    if level == DROPPED_LEVEL:
        return render("attendance_dropped", course=course)
    return render("attendance_warning", course=course, level=level)


def exam_seats(lines: Sequence[str]) -> str:
    """R12: one message, one line per new or changed exam (`exam_seat`, changed
    ones marked "(changed)"). Lines that don't fit `MAX_MESSAGE_CHARS` are counted
    in an "and N more" line."""
    if len(lines) == 1:
        return f"{EXAM_SEATS_HEADER} {lines[0]}"
    text = EXAM_SEATS_HEADER
    for shown, line in enumerate(lines):
        longer = f"{text}\n• {line}"
        left = len(lines) - shown - 1
        if len(longer) + (len(_more_seats(left)) if left else 0) > MAX_MESSAGE_CHARS:
            return text + _more_seats(left + 1)
        text = longer
    return text


def _more_seats(count: int) -> str:
    return f"\n…and {count} more. Ask your AI app for all your exam seats."


# Edited announcements (T119, P13 R10)

ANNOUNCEMENT_EXCERPT_CHARS = 300
"""The longest excerpt of an announcement's change (Q1, "about 300 characters")."""
FULL_ANNOUNCEMENT = "Ask your AI app for the full announcement."

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_EMPHASIS = re.compile(r"(?<!\\)(?:\*\*|\*|~~|`)")
_ESCAPE = re.compile(r"\\(.)")


def announcement_changed(course: str, diff: str | None) -> str:
    """R10: "✏️ MATH 203: announcement changed", then an excerpt of `diff` (the
    `announcement_diff` Markdown list) and `FULL_ANNOUNCEMENT`. With no diff (no
    earlier version to compare with), the first line only."""
    head = render("announcement_changed", course=course)
    excerpt = announcement_excerpt(diff or "")
    return f"{head}\n{excerpt}\n{FULL_ANNOUNCEMENT}" if excerpt else head


def announcement_excerpt(diff: str) -> str:
    """The diff's lines as plain text (no list marks, links or emphasis), cut at
    `ANNOUNCEMENT_EXCERPT_CHARS` with "…"."""
    lines = (_plain(line) for line in diff.splitlines())
    text = "\n".join(line for line in lines if line)
    if len(text) > ANNOUNCEMENT_EXCERPT_CHARS:
        text = text[: ANNOUNCEMENT_EXCERPT_CHARS - 1].rstrip() + "…"
    return text


def _plain(line: str) -> str:
    text = line.strip().removeprefix("- ")
    text = _LINK.sub(r"\1", text)
    text = _AUTOLINK.sub(r"\1", text)
    text = _EMPHASIS.sub("", text)
    text = _ESCAPE.sub(r"\1", text)
    return " ".join(text.split())


# Grade values (T136): only for a student who sent /grades on.

GRADE_VALUE_CATEGORIES: frozenset[Category] = frozenset(
    {Category.MIDTERMS, Category.COURSE_GRADES}
)
"""The only categories whose messages may carry a grade value. The transcript
still says only that it was updated."""
GRADE_VALUES_HINT = "💡 Send /grades on to see your grades right here."
"""Ends a grade message when the student hasn't turned on /grades."""
MAX_GRADE_VALUE_CHARS = 40
"""A value longer than this is cut, like a slot value."""
SPOILER = "spoiler"


def with_grade_hint(message: str) -> str:
    """A grade message (or summary) with `GRADE_VALUES_HINT` on its own line."""
    return f"{message}\n{GRADE_VALUES_HINT}"


def with_grade_value(message: str, value: str | None) -> tuple[str, Entities]:
    """`message` (a grade template's text) with `value` after it as a spoiler, e.g.
    "📝 CSEN 401: new grade: Quiz 2: 8/10" with "8/10" hidden until tapped. No
    value, the message alone."""
    shown = _clean_value(value)
    if not shown:
        return message, ()
    head = f"{message}: "
    text = head + shown
    return text, (TextEntity(SPOILER, utf16_len(head), utf16_len(shown)),)


def grade_values_summary(
    grades: Sequence[tuple[str, str | None]],
) -> tuple[str, Entities]:
    """More than `SUMMARY_THRESHOLD` new grades for a student who sent /grades on
    (P13 R19, T136): one message with a line per grade, its value a spoiler.
    `grades` are (message, value) pairs. Lines that don't fit `MAX_MESSAGE_CHARS`
    are counted in an "and N more" line."""
    text = f"📝 {len(grades)} new grades:"
    entities: list[TextEntity] = []
    for shown, (message, value) in enumerate(grades):
        line, line_entities = with_grade_value(message.removeprefix("📝 "), value)
        head = f"{text}\n• "
        left = len(grades) - shown - 1
        more = len(_more_grades(left)) if left else 0
        if len(head) + len(line) + more > MAX_MESSAGE_CHARS:
            return text + _more_grades(left + 1), tuple(entities)
        offset = utf16_len(head)
        entities += [
            TextEntity(entity.type, entity.offset + offset, entity.length)
            for entity in line_entities
        ]
        text = head + line
    return text, tuple(entities)


def _more_grades(count: int) -> str:
    return f"\n…and {count} more. Ask your AI app for all your grades."


def _clean_value(value: str | None) -> str:
    text = " ".join((value or "").split())
    if len(text) > MAX_GRADE_VALUE_CHARS:
        text = text[: MAX_GRADE_VALUE_CHARS - 1] + "…"
    return text
