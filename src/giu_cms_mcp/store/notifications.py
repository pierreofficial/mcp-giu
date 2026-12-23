"""The notifications tables and their store functions (T113, data-model.md#notifications-d18).

Opt-in Telegram notifications (M14, P13, D18). Every per-user table references
`users.id` with `ON DELETE CASCADE`, so disconnecting the last connection, "disconnect
all devices" or 90 days unused deletes all of a student's notification rows with
them. No table stores a grade value, a message text or a plain username: what was
seen is kept only as keyed hashes made by `giu_cms_mcp.notify.keys.NotifyHasher`.

The per-user functions take a SQLAlchemy `Connection` and the caller's user ID, and
touch only that student's rows. They run in the caller's transaction, so a state
change and the deletion of the notifications copy can commit together (D18
decision 1.4). The notifier calls them as `unimcp_notifier`, whose grants
(`store/notifier_role.py`) cover exactly these tables, `rate_budget`, the `users`
columns below and what invalidating connections needs; `web` and the worker call
them as `unimcp_app`.

`users` columns added for every student by the same migration (0019):

- `last_auth_ok_at`: last successful NTLM login (CMS or portal), `record_auth_ok`.
- `cms_auth_failed_at`, `portal_auth_failed_at`: the first 401 since the last
  sign-in. A CMS 401 sets both, a portal 401 only the portal one (T111 F2, D18
  decision 2.4); `record_auth_failure`. Don't log in to a system whose flag is set
  (`AuthHealth.may_log_in`); a new sign-in clears both (`record_sign_in`).
- `password_changed_at`: the estimated password change (`record_sign_in`, T123).
- `notify_state`: `NotifyState`, or null if never turned on.

The worker's hourly retention sweep calls `delete_old_sent_log` and
`delete_expired_link_codes`. `rate_budget` has no functions here: the shared
rate budget (`giu_cms_mcp.cms.rate_budget`, T116) owns its reads and writes.
"""

import hashlib
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    Index,
    LargeBinary,
    PrimaryKeyConstraint,
    Table,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    and_,
    case,
    delete,
    exists,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, DOUBLE_PRECISION, insert

from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.oauth import metadata
from giu_cms_mcp.store.vault import connections, users

LINK_CODE_LIFETIME = timedelta(minutes=30)
"""How long a `t.me/<bot>?start=<code>` link works (P13 R3)."""
SENT_LOG_RETENTION = timedelta(days=90)
"""`notify_sent_log` rows older than this are deleted by the worker."""
QUIET_HOURS_TIME_ZONE = "Africa/Cairo"
"""The time zone of `quiet_start` and `quiet_end`."""
DEFAULT_QUIET_START = time(0, 0)
DEFAULT_QUIET_END = time(7, 0)


class NotifyState(StrEnum):
    """`users.notify_state`; null means notifications were never turned on."""

    PENDING = "pending"
    """The copy is written; waiting for Start in Telegram."""
    ON = "on"
    """The only state in which the notifier checks the student (T111)."""
    AUTH_STOPPED = "auth_stopped"
    """Stopped by the first 401; the copy is deleted."""
    OFF = "off"
    """Turned off, unlinked, or the link code expired unused; no copy."""


class Upstream(StrEnum):
    """A university system the server logs in to; also `rate_budget.upstream`."""

    CMS = "cms"
    PORTAL = "portal"


class RunResult(StrEnum):
    """`notify_schedule.last_result`."""

    OK = "ok"
    BASELINE = "baseline"
    """The first check of a category: what is there is recorded, nothing is sent."""
    CLOSED = "closed"
    LOCKED = "locked"
    """The transcript is locked."""
    RATE_LIMITED = "rate_limited"
    ERROR = "error"


class Category(StrEnum):
    """What a student can be notified about (P13 R9-R15, T115): the values of
    `notification_settings.categories` and `notify_schedule.category`."""

    CMS_CONTENT = "cms_content"
    """New CMS content and announcements (R9)."""
    ANNOUNCEMENT_CHANGES = "announcement_changes"
    """Edited announcements (R10)."""
    ATTENDANCE_WARNINGS = "attendance_warnings"
    """A new or higher attendance warning (R11)."""
    EXAM_SEATS = "exam_seats"
    """Published or changed exam seats (R12)."""
    MIDTERMS = "midterms"
    """Midterm results (R13); needs grade access."""
    TRANSCRIPT = "transcript"
    """Transcript changes (R14); needs grade access."""
    COURSE_GRADES = "course_grades"
    """Quiz and assignment grades (R15); needs grade access."""


GRADE_CATEGORIES: frozenset[Category] = frozenset(
    {Category.MIDTERMS, Category.TRANSCRIPT, Category.COURSE_GRADES}
)
"""Categories that read grades: only with grade access (P13 R6). Turning grade
access off removes them from the student's settings (`drop_grade_categories`)."""

CATEGORY_LABELS: dict[Category, str] = {
    Category.CMS_CONTENT: "New CMS content and announcements",
    Category.ANNOUNCEMENT_CHANGES: "Edited announcements",
    Category.ATTENDANCE_WARNINGS: "Attendance warnings",
    Category.EXAM_SEATS: "Exam seats",
    Category.MIDTERMS: "Midterm results",
    Category.TRANSCRIPT: "Transcript",
    Category.COURSE_GRADES: "Course grades",
}
"""What the tools and the bot call each category."""


def default_categories(*, grade_access: bool) -> tuple[Category, ...]:
    """The categories a new link turns on: every one the student can use (P13 R5)."""
    return tuple(c for c in Category if grade_access or c not in GRADE_CATEGORIES)


DISPLAY_NAME_MAX_LENGTH = 64


def clean_display_name(name: str | None) -> str | None:
    """A Telegram name as stored in `telegram_links.display_name`: control and
    format characters removed, whitespace collapsed, at most 64 characters.
    `None` if nothing is left. It is still untrusted: escape it where it is shown."""
    if name is None:
        return None
    kept = "".join(
        " " if char.isspace() else char
        for char in name
        if char.isspace() or not unicodedata.category(char).startswith("C")
    )
    cleaned = " ".join(kept.split())[:DISPLAY_NAME_MAX_LENGTH].strip()
    return cleaned or None


def _user_id(table: str) -> Column[UUID]:
    return Column(
        "user_id",
        Uuid,
        ForeignKey(users.c.id, name=f"{table}_user_id_fkey", ondelete="CASCADE"),
        nullable=False,
    )


# Mirror migration 0019 (and 0021 for `display_name`); Core only, no ORM. They
# share the identity tables' metadata so the foreign keys to `users` resolve.
telegram_links = Table(
    "telegram_links",
    metadata,
    _user_id("telegram_links"),
    Column("chat_id", BigInteger, nullable=False),
    Column("linked_at", DateTime(timezone=True), nullable=False),
    Column("display_name", Text, nullable=True),
    PrimaryKeyConstraint("user_id", name="telegram_links_pkey"),
    UniqueConstraint("chat_id", name="telegram_links_chat_id_key"),
)

telegram_link_codes = Table(
    "telegram_link_codes",
    metadata,
    Column("code_hash", LargeBinary, nullable=False),
    _user_id("telegram_link_codes"),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("code_hash", name="telegram_link_codes_pkey"),
    CheckConstraint(
        "octet_length(code_hash) = 32", name="telegram_link_codes_code_hash_check"
    ),
    Index("telegram_link_codes_user_id_idx", "user_id"),
    Index("telegram_link_codes_expires_at_idx", "expires_at"),
)

notification_settings = Table(
    "notification_settings",
    metadata,
    _user_id("notification_settings"),
    Column(
        "categories",
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'::text[]"),
    ),
    Column("quiet_start", Time, nullable=True, server_default=text("'00:00'")),
    Column("quiet_end", Time, nullable=True, server_default=text("'07:00'")),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("show_grade_values", Boolean, nullable=False, server_default=text("false")),
    PrimaryKeyConstraint("user_id", name="notification_settings_pkey"),
    CheckConstraint(
        "(quiet_start IS NULL) = (quiet_end IS NULL)",
        name="notification_settings_quiet_hours_check",
    ),
)

notifier_vault = Table(
    "notifier_vault",
    metadata,
    _user_id("notifier_vault"),
    Column("id", Uuid, nullable=False),
    Column("ciphertext", LargeBinary, nullable=False),
    Column("nonce", LargeBinary, nullable=False),
    Column("wrapped_key", LargeBinary, nullable=False),
    Column("key_version", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", name="notifier_vault_pkey"),
    UniqueConstraint("id", name="notifier_vault_id_key"),
)

notify_schedule = Table(
    "notify_schedule",
    metadata,
    _user_id("notify_schedule"),
    Column("category", Text, nullable=False),
    Column("next_due_at", DateTime(timezone=True), nullable=False),
    Column("last_run_at", DateTime(timezone=True), nullable=True),
    Column("last_result", Text, nullable=True),
    PrimaryKeyConstraint("user_id", "category", name="notify_schedule_pkey"),
    CheckConstraint(
        "last_result IN ('ok', 'baseline', 'closed', 'locked', 'rate_limited',"
        " 'error')",
        name="notify_schedule_last_result_check",
    ),
    Index("notify_schedule_next_due_at_idx", "next_due_at"),
)

notify_fingerprints = Table(
    "notify_fingerprints",
    metadata,
    _user_id("notify_fingerprints"),
    Column("category", Text, nullable=False),
    Column("item_key", LargeBinary, nullable=False),
    Column("fingerprint", LargeBinary, nullable=False),
    Column("seen_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint(
        "user_id", "category", "item_key", name="notify_fingerprints_pkey"
    ),
    CheckConstraint(
        "octet_length(item_key) = 32 AND octet_length(fingerprint) = 32",
        name="notify_fingerprints_hmac_check",
    ),
)

notify_seen_feed = Table(
    "notify_seen_feed",
    metadata,
    _user_id("notify_seen_feed"),
    Column("max_notification_id", BigInteger, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", name="notify_seen_feed_pkey"),
)

notify_sent_log = Table(
    "notify_sent_log",
    metadata,
    _user_id("notify_sent_log"),
    Column("event_key", LargeBinary, nullable=False),
    Column("sent_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("user_id", "event_key", name="notify_sent_log_pkey"),
    CheckConstraint(
        "octet_length(event_key) = 32", name="notify_sent_log_event_key_check"
    ),
    Index("notify_sent_log_sent_at_idx", "sent_at"),
)

rate_budget = Table(
    "rate_budget",
    metadata,
    # One row per upstream, seeded by migration 0020 and locked with `SELECT ... FOR
    # UPDATE` by `giu_cms_mcp.cms.rate_budget.SharedRateBudget` (T116). Times are
    # seconds since the Unix epoch on the Postgres clock.
    Column("upstream", Text, nullable=False),
    Column("tokens", DOUBLE_PRECISION),
    Column("tokens_at", DOUBLE_PRECISION),
    Column(
        "sends", ARRAY(DOUBLE_PRECISION), nullable=False, server_default=text("'{}'")
    ),
    Column(
        "live_sends",
        ARRAY(DOUBLE_PRECISION),
        nullable=False,
        server_default=text("'{}'"),
    ),
    Column("background_tokens", DOUBLE_PRECISION),
    Column("background_tokens_at", DOUBLE_PRECISION),
    Column(
        "background_sends",
        ARRAY(DOUBLE_PRECISION),
        nullable=False,
        server_default=text("'{}'"),
    ),
    Column("live_sent", BigInteger, nullable=False, server_default=text("0")),
    Column("live_refused", BigInteger, nullable=False, server_default=text("0")),
    Column("background_sent", BigInteger, nullable=False, server_default=text("0")),
    PrimaryKeyConstraint("upstream", name="rate_budget_pkey"),
    CheckConstraint("upstream IN ('cms', 'portal')", name="rate_budget_upstream_check"),
    CheckConstraint(
        "live_sent >= 0 AND live_refused >= 0 AND background_sent >= 0",
        name="rate_budget_counts_check",
    ),
)

PER_USER_TABLES = (
    telegram_links,
    telegram_link_codes,
    notification_settings,
    notifier_vault,
    notify_schedule,
    notify_fingerprints,
    notify_seen_feed,
    notify_sent_log,
)
"""The notifications tables with a `user_id`; `rate_budget` has none."""

NOTIFICATION_TABLES = (*PER_USER_TABLES, rate_budget)


# Sign-in health and `notify_state` (`users` columns)


@dataclass(frozen=True, slots=True)
class AuthHealth:
    """A student's sign-in health columns and notifications state."""

    last_auth_ok_at: datetime | None
    cms_auth_failed_at: datetime | None
    portal_auth_failed_at: datetime | None
    password_changed_at: datetime | None
    notify_state: NotifyState | None

    def may_log_in(self, upstream: Upstream) -> bool:
        """False once `upstream` has refused the password since the last sign-in.

        Read under the per-student lock before an NTLM login, so the password is
        tried at most once per system after it stops working (D18 decision 2.4).
        """
        if upstream is Upstream.CMS:
            return self.cms_auth_failed_at is None
        return self.portal_auth_failed_at is None


def get_auth_health(connection: Connection, user_id: UUID) -> AuthHealth | None:
    """The student's `AuthHealth`, or `None` if the user doesn't exist."""
    row = connection.execute(
        select(
            users.c.last_auth_ok_at,
            users.c.cms_auth_failed_at,
            users.c.portal_auth_failed_at,
            users.c.password_changed_at,
            users.c.notify_state,
        ).where(users.c.id == user_id)
    ).first()
    if row is None:
        return None
    state = None if row.notify_state is None else NotifyState(row.notify_state)
    return AuthHealth(
        row.last_auth_ok_at,
        row.cms_auth_failed_at,
        row.portal_auth_failed_at,
        row.password_changed_at,
        state,
    )


def record_auth_ok(connection: Connection, user_id: UUID, now: datetime) -> None:
    """A successful NTLM login to the CMS or the portal (not every request)."""
    connection.execute(
        update(users).where(users.c.id == user_id).values(last_auth_ok_at=now)
    )


def record_auth_failure(
    connection: Connection, user_id: UUID, upstream: Upstream, now: datetime
) -> None:
    """A 401 from `upstream`. A CMS 401 sets both flags (an expired password fails
    everywhere), a portal 401 only the portal one (T111 F2). A flag already set
    keeps its time: it records the first 401 since the last sign-in."""
    values = {
        "portal_auth_failed_at": func.coalesce(users.c.portal_auth_failed_at, now)
    }
    if upstream is Upstream.CMS:
        values["cms_auth_failed_at"] = func.coalesce(users.c.cms_auth_failed_at, now)
    connection.execute(update(users).where(users.c.id == user_id).values(**values))


def record_sign_in(connection: Connection, user_id: UUID, now: datetime) -> None:
    """A new sign-in: the password works. Clears both 401 flags and sets
    `last_auth_ok_at`. If a flag was set, the password was probably changed since
    the last successful login, so `password_changed_at` becomes that earlier
    `last_auth_ok_at` (data-model.md, T123)."""
    failed = users.c.cms_auth_failed_at.is_not(
        None
    ) | users.c.portal_auth_failed_at.is_not(None)
    connection.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(
            # SET expressions read the row as it was before this update.
            password_changed_at=case(
                (failed, users.c.last_auth_ok_at), else_=users.c.password_changed_at
            ),
            last_auth_ok_at=now,
            cms_auth_failed_at=None,
            portal_auth_failed_at=None,
        )
    )


def set_notify_state(
    connection: Connection, user_id: UUID, state: NotifyState | None
) -> None:
    connection.execute(
        update(users).where(users.c.id == user_id).values(notify_state=state)
    )


# Telegram link and link codes


def link_chat(
    connection: Connection,
    user_id: UUID,
    chat_id: int,
    now: datetime,
    *,
    display_name: str | None = None,
) -> None:
    """Link `chat_id` to the student, replacing their earlier chat.

    `display_name` is the Telegram name sent with `/start`, cleaned with
    `clean_display_name`. A chat linked to another student raises `IntegrityError`;
    check `chat_owner` first to refuse it with a message (T115).
    """
    name = clean_display_name(display_name)
    statement = insert(telegram_links).values(
        user_id=user_id, chat_id=chat_id, linked_at=now, display_name=name
    )
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[telegram_links.c.user_id],
            set_={
                "chat_id": statement.excluded.chat_id,
                "linked_at": now,
                "display_name": name,
            },
        )
    )


@dataclass(frozen=True, slots=True)
class TelegramLink:
    """The student's linked chat. `display_name` is untrusted text."""

    chat_id: int
    linked_at: datetime
    display_name: str | None


def get_telegram_link(connection: Connection, user_id: UUID) -> TelegramLink | None:
    """The student's linked chat with its Telegram name, or `None`."""
    row = connection.execute(
        select(
            telegram_links.c.chat_id,
            telegram_links.c.linked_at,
            telegram_links.c.display_name,
        ).where(telegram_links.c.user_id == user_id)
    ).first()
    if row is None:
        return None
    return TelegramLink(row.chat_id, row.linked_at, row.display_name)


def linked_chat(connection: Connection, user_id: UUID) -> int | None:
    """The student's linked chat ID, or `None`."""
    return connection.execute(
        select(telegram_links.c.chat_id).where(telegram_links.c.user_id == user_id)
    ).scalar_one_or_none()


def chat_owner(connection: Connection, chat_id: int) -> UUID | None:
    """The student a chat is linked to, for commands that arrive from Telegram."""
    return connection.execute(
        select(telegram_links.c.user_id).where(telegram_links.c.chat_id == chat_id)
    ).scalar_one_or_none()


def unlink_chat(connection: Connection, user_id: UUID) -> bool:
    """Forget the student's chat. True if one was linked."""
    result = connection.execute(
        delete(telegram_links).where(telegram_links.c.user_id == user_id)
    )
    return result.rowcount > 0


def link_code_hash(code: Secret[str]) -> bytes:
    """`telegram_link_codes.code_hash`: SHA-256 of the code. The code is random
    (at least 128 bits), so no key is needed; the code itself is never stored."""
    return hashlib.sha256(code.get_secret_value().encode()).digest()


def add_link_code(
    connection: Connection, user_id: UUID, code_hash: bytes, now: datetime
) -> datetime:
    """Store a new link code for the student and return when it expires.

    The student's earlier unused codes are deleted, so only the newest link works
    (T111 F3).
    """
    expires_at = now + LINK_CODE_LIFETIME
    connection.execute(
        delete(telegram_link_codes).where(telegram_link_codes.c.user_id == user_id)
    )
    connection.execute(
        insert(telegram_link_codes).values(
            code_hash=code_hash, user_id=user_id, expires_at=expires_at
        )
    )
    return expires_at


def redeem_link_code(
    connection: Connection, code_hash: bytes, now: datetime
) -> UUID | None:
    """Use a link code: delete it and return its student, or `None` if it is
    unknown or expired. The delete makes it single-use even when two `/start`
    messages race (T111 F3)."""
    return connection.execute(
        delete(telegram_link_codes)
        .where(
            telegram_link_codes.c.code_hash == code_hash,
            telegram_link_codes.c.expires_at > now,
        )
        .returning(telegram_link_codes.c.user_id)
    ).scalar_one_or_none()


def delete_link_codes(connection: Connection, user_id: UUID) -> int:
    """Delete the student's unused link codes."""
    result = connection.execute(
        delete(telegram_link_codes).where(telegram_link_codes.c.user_id == user_id)
    )
    return result.rowcount


@dataclass(frozen=True, slots=True)
class LinkedUse:
    """A linked student and when they last used an active connection."""

    user_id: UUID
    chat_id: int
    last_used_at: datetime | None
    """The newest `last_used_at` of their active connections; `None` if none is
    active."""


def linked_connection_use(connection: Connection) -> list[LinkedUse]:
    """Every linked student, whatever their `notify_state`, with their latest
    connection use, for the connection-expiry warnings (P13 R34, T115). Reads
    `connections` only; it never marks a connection used."""
    last_use = (
        select(
            connections.c.user_id,
            func.max(connections.c.last_used_at).label("last_used_at"),
        )
        .where(connections.c.status == "active")
        .group_by(connections.c.user_id)
        .subquery()
    )
    rows = connection.execute(
        select(
            telegram_links.c.user_id,
            telegram_links.c.chat_id,
            last_use.c.last_used_at,
        )
        .outerjoin(last_use, last_use.c.user_id == telegram_links.c.user_id)
        .order_by(telegram_links.c.user_id)
    ).all()
    return [LinkedUse(row.user_id, row.chat_id, row.last_used_at) for row in rows]


# Settings


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """What the student is notified about, and their quiet hours (Africa/Cairo).

    `quiet_start` and `quiet_end` are both set or both `None` (turned off).
    `show_grade_values` is the student's `/grades on` (T136): new midterm and
    course grades show in the message itself; off (the default), the message says
    only that a grade is out. It only counts while they have grade access.
    """

    categories: tuple[str, ...] = ()
    quiet_start: time | None = DEFAULT_QUIET_START
    quiet_end: time | None = DEFAULT_QUIET_END
    show_grade_values: bool = False

    def __post_init__(self) -> None:
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("Quiet hours need both a start and an end, or neither.")


def get_notification_settings(
    connection: Connection, user_id: UUID
) -> NotificationSettings | None:
    """The student's settings, or `None` if they never saved any."""
    row = connection.execute(
        select(
            notification_settings.c.categories,
            notification_settings.c.quiet_start,
            notification_settings.c.quiet_end,
            notification_settings.c.show_grade_values,
        ).where(notification_settings.c.user_id == user_id)
    ).first()
    if row is None:
        return None
    return NotificationSettings(
        tuple(row.categories), row.quiet_start, row.quiet_end, row.show_grade_values
    )


def save_notification_settings(
    connection: Connection,
    user_id: UUID,
    settings: NotificationSettings,
    now: datetime,
) -> None:
    values = {
        "categories": list(settings.categories),
        "quiet_start": settings.quiet_start,
        "quiet_end": settings.quiet_end,
        "show_grade_values": settings.show_grade_values,
        "updated_at": now,
    }
    statement = insert(notification_settings).values(user_id=user_id, **values)
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[notification_settings.c.user_id], set_=values
        )
    )


def ensure_notification_settings(
    connection: Connection, user_id: UUID, *, grade_access: bool, now: datetime
) -> NotificationSettings:
    """The student's settings, first saving the defaults if they have none: every
    category they can use (P13 R5) and quiet hours 00:00-07:00 (R7)."""
    settings = get_notification_settings(connection, user_id)
    if settings is None:
        settings = NotificationSettings(default_categories(grade_access=grade_access))
        save_notification_settings(connection, user_id, settings, now)
    return settings


def drop_grade_categories(connection: Connection, user_id: UUID, now: datetime) -> None:
    """Grade access was turned off: remove the grade categories from the student's
    settings and stop their checks (P13 R6), and turn off showing grades in the
    messages (T136). Signing in with grade access again doesn't add them back; the
    student turns them on again."""
    settings = get_notification_settings(connection, user_id)
    if settings is not None and (
        settings.show_grade_values
        or any(c in GRADE_CATEGORIES for c in settings.categories)
    ):
        kept = tuple(c for c in settings.categories if c not in GRADE_CATEGORIES)
        save_notification_settings(
            connection,
            user_id,
            NotificationSettings(kept, settings.quiet_start, settings.quiet_end),
            now,
        )
    unschedule_checks(connection, user_id, GRADE_CATEGORIES)


def sync_schedule(
    connection: Connection, user_id: UUID, categories: Iterable[str], now: datetime
) -> None:
    """Make the student's `notify_schedule` rows match `categories`: a newly turned
    on category is due at `now` (its first check is the baseline), one already
    scheduled keeps its time, and the others are deleted."""
    wanted = sorted(set(categories))
    stale = delete(notify_schedule).where(notify_schedule.c.user_id == user_id)
    if wanted:
        stale = stale.where(notify_schedule.c.category.not_in(wanted))
    connection.execute(stale)
    if wanted:
        connection.execute(
            insert(notify_schedule)
            .values(
                [
                    {"user_id": user_id, "category": category, "next_due_at": now}
                    for category in wanted
                ]
            )
            .on_conflict_do_nothing(
                index_elements=[notify_schedule.c.user_id, notify_schedule.c.category]
            )
        )


# The notifications copy (`notifier_vault`)


@dataclass(frozen=True, slots=True)
class NotifierCopy:
    """The encrypted notifications copy of a student's username and NT hash.

    Sealed and opened by T114: AES-256-GCM under a data key wrapped with
    RSA-OAEP-256 under `notifier-vault-key` version `key_version`; the user ID and
    `id` are the associated data. Nothing here is readable without that key.
    """

    id: UUID
    ciphertext: bytes
    nonce: bytes
    wrapped_key: bytes
    key_version: str
    created_at: datetime


def save_copy(connection: Connection, user_id: UUID, copy: NotifierCopy) -> None:
    """Write the student's copy, replacing an earlier one."""
    values = {
        "id": copy.id,
        "ciphertext": copy.ciphertext,
        "nonce": copy.nonce,
        "wrapped_key": copy.wrapped_key,
        "key_version": copy.key_version,
        "created_at": copy.created_at,
    }
    statement = insert(notifier_vault).values(user_id=user_id, **values)
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[notifier_vault.c.user_id], set_=values
        )
    )


def load_copy(connection: Connection, user_id: UUID) -> NotifierCopy | None:
    row = connection.execute(
        select(
            notifier_vault.c.id,
            notifier_vault.c.ciphertext,
            notifier_vault.c.nonce,
            notifier_vault.c.wrapped_key,
            notifier_vault.c.key_version,
            notifier_vault.c.created_at,
        ).where(notifier_vault.c.user_id == user_id)
    ).first()
    if row is None:
        return None
    return NotifierCopy(
        row.id,
        row.ciphertext,
        row.nonce,
        row.wrapped_key,
        row.key_version,
        row.created_at,
    )


def delete_copy(
    connection: Connection, user_id: UUID, *, copy_id: UUID | None = None
) -> bool:
    """Delete the student's copy, or only copy `copy_id` if given (so a newer copy
    written meanwhile is kept). True if one was deleted."""
    statement = delete(notifier_vault).where(notifier_vault.c.user_id == user_id)
    if copy_id is not None:
        statement = statement.where(notifier_vault.c.id == copy_id)
    return connection.execute(statement).rowcount > 0


DELETE_ALL_COPIES = text(
    "WITH gone AS (DELETE FROM notifier_vault RETURNING user_id),"
    " turned_off AS (UPDATE users SET notify_state = 'off'"
    " WHERE id IN (SELECT user_id FROM gone)"
    " AND notify_state IN ('pending', 'on', 'auth_stopped') RETURNING id)"
    " SELECT count(*) FROM gone"
)
"""Every notifications copy deleted, and their students' notifications turned off,
in one statement (T126, the "suspected notifier compromise" runbook, F1). Telegram
links stay, so every linked student can still be told what happened."""


def delete_all_copies(connection: Connection) -> int:
    """Run `DELETE_ALL_COPIES`; how many copies were deleted."""
    return int(connection.execute(DELETE_ALL_COPIES).scalar_one())


def copies_to_rewrap(
    connection: Connection,
    key_version: str,
    limit: int,
    *,
    after: UUID | None = None,
) -> list[tuple[UUID, NotifierCopy]]:
    """Up to `limit` copies wrapped under any version but `key_version`, as
    (user ID, copy) in user ID order, from after the user ID `after`; locked until
    the transaction ends (`FOR UPDATE SKIP LOCKED`, so two re-wraps never take the
    same copy). For key rotation (T114, T111 F9)."""
    query = select(
        notifier_vault.c.user_id,
        notifier_vault.c.id,
        notifier_vault.c.ciphertext,
        notifier_vault.c.nonce,
        notifier_vault.c.wrapped_key,
        notifier_vault.c.key_version,
        notifier_vault.c.created_at,
    ).where(notifier_vault.c.key_version != key_version)
    if after is not None:
        query = query.where(notifier_vault.c.user_id > after)
    rows = connection.execute(
        query.order_by(notifier_vault.c.user_id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    return [
        (
            row.user_id,
            NotifierCopy(
                row.id,
                row.ciphertext,
                row.nonce,
                row.wrapped_key,
                row.key_version,
                row.created_at,
            ),
        )
        for row in rows
    ]


def update_wrapped_key(
    connection: Connection,
    user_id: UUID,
    copy_id: UUID,
    wrapped_key: bytes,
    key_version: str,
) -> bool:
    """Replace the wrapped data key of the student's copy `copy_id` (key rotation).

    The ciphertext stays: the key version isn't part of the associated data. False
    if the student's copy is gone or was replaced by a new one meanwhile.
    """
    result = connection.execute(
        update(notifier_vault)
        .where(notifier_vault.c.user_id == user_id, notifier_vault.c.id == copy_id)
        .values(wrapped_key=wrapped_key, key_version=key_version)
    )
    return result.rowcount > 0


def count_copies_by_version(connection: Connection) -> dict[str, int]:
    """How many copies each key version wraps. An old version can be disabled in
    Key Vault once it is no longer here (T111 F9)."""
    rows = connection.execute(
        select(notifier_vault.c.key_version, func.count()).group_by(
            notifier_vault.c.key_version
        )
    ).all()
    return {version: count for version, count in rows}


# Schedule


@dataclass(frozen=True, slots=True)
class DueCheck:
    user_id: UUID
    category: str


def schedule_check(
    connection: Connection, user_id: UUID, category: str, next_due_at: datetime
) -> None:
    """Schedule the student's next check of `category`, keeping its last result."""
    statement = insert(notify_schedule).values(
        user_id=user_id, category=category, next_due_at=next_due_at
    )
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[notify_schedule.c.user_id, notify_schedule.c.category],
            set_={"next_due_at": next_due_at},
        )
    )


def unschedule_checks(
    connection: Connection, user_id: UUID, categories: Iterable[str] | None = None
) -> int:
    """Stop the student's checks of `categories` (default: all of them)."""
    statement = delete(notify_schedule).where(notify_schedule.c.user_id == user_id)
    if categories is not None:
        statement = statement.where(notify_schedule.c.category.in_(list(categories)))
    return connection.execute(statement).rowcount


def claim_due_checks(
    connection: Connection,
    now: datetime,
    limit: int,
    categories: Iterable[str] | None = None,
) -> list[DueCheck]:
    """Lock up to `limit` checks due at `now`, oldest first, for this transaction.

    Only students whose `notify_state` is `on` are picked: a pending copy is never
    used (T111). Rows another notifier transaction holds are skipped (`FOR UPDATE
    SKIP LOCKED`). `categories` limits the claim (the portal switch leaves the CMS
    ones). Quiet hours and the per-student lock are the caller's (T117).
    """
    statement = (
        select(notify_schedule.c.user_id, notify_schedule.c.category)
        .join(users, users.c.id == notify_schedule.c.user_id)
        .where(
            notify_schedule.c.next_due_at <= now,
            users.c.notify_state == NotifyState.ON,
        )
        .order_by(notify_schedule.c.next_due_at)
        .limit(limit)
        .with_for_update(of=notify_schedule, skip_locked=True)
    )
    if categories is not None:
        statement = statement.where(notify_schedule.c.category.in_(list(categories)))
    rows = connection.execute(statement).all()
    return [DueCheck(row.user_id, row.category) for row in rows]


def claim_soon_checks(
    connection: Connection,
    user_ids: Iterable[UUID],
    deadlines: Mapping[str, datetime],
) -> list[DueCheck]:
    """Lock, for this transaction, the checks of `user_ids` due by their category's
    deadline in `deadlines`, so a round can run them early, with checks that are
    due anyway (T117: one login instead of one per category). Rows another
    notifier transaction holds are skipped; this one's own claims come back too."""
    students = list(user_ids)
    if not students or not deadlines:
        return []
    statement = (
        select(notify_schedule.c.user_id, notify_schedule.c.category)
        .join(users, users.c.id == notify_schedule.c.user_id)
        .where(
            notify_schedule.c.user_id.in_(students),
            users.c.notify_state == NotifyState.ON,
            or_(
                *(
                    and_(
                        notify_schedule.c.category == category,
                        notify_schedule.c.next_due_at <= deadline,
                    )
                    for category, deadline in deadlines.items()
                )
            ),
        )
        .with_for_update(of=notify_schedule, skip_locked=True)
    )
    rows = connection.execute(statement).all()
    return [DueCheck(row.user_id, row.category) for row in rows]


def lease_checks(
    connection: Connection, checks: Iterable[DueCheck], until: datetime
) -> None:
    """Move claimed checks' `next_due_at` to `until`, so no other notifier claims
    them while this one runs them; `record_check` then sets the real next time."""
    for check in checks:
        connection.execute(
            update(notify_schedule)
            .where(
                notify_schedule.c.user_id == check.user_id,
                notify_schedule.c.category == check.category,
            )
            .values(next_due_at=until)
        )


def pull_in_checks(connection: Connection, category: str, latest: datetime) -> int:
    """Bring every student's next `category` check forward to `latest` at most
    (the faster cadence after a new exam seat or transcript change, P13 R12, R14)."""
    return connection.execute(
        update(notify_schedule)
        .where(
            notify_schedule.c.category == category,
            notify_schedule.c.next_due_at > latest,
        )
        .values(next_due_at=latest)
    ).rowcount


def last_results(connection: Connection, user_id: UUID) -> dict[str, RunResult | None]:
    """Each of the student's scheduled categories and its last result."""
    rows = connection.execute(
        select(notify_schedule.c.category, notify_schedule.c.last_result).where(
            notify_schedule.c.user_id == user_id
        )
    ).all()
    return {
        row.category: None if row.last_result is None else RunResult(row.last_result)
        for row in rows
    }


def lock_student_login(connection: Connection, user_id: UUID) -> None:
    """Take the per-student login lock until this transaction ends (D18 decision
    2.4, T111 F2): held from reading the auth flags, through the NTLM handshake, to
    recording the result. The notifier takes it (T117); web's 401 handling (T122)
    must take this same lock."""
    key = f"student_login:{user_id}"
    connection.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
    )


def record_check(
    connection: Connection,
    user_id: UUID,
    category: str,
    result: RunResult,
    now: datetime,
    next_due_at: datetime,
) -> None:
    """Record a finished check and when the next one is due."""
    connection.execute(
        update(notify_schedule)
        .where(
            notify_schedule.c.user_id == user_id,
            notify_schedule.c.category == category,
        )
        .values(last_run_at=now, last_result=result, next_due_at=next_due_at)
    )


# Fingerprints and the feed


def get_fingerprints(
    connection: Connection, user_id: UUID, category: str
) -> dict[bytes, bytes]:
    """The student's `item_key` to `fingerprint` map for `category`."""
    rows = connection.execute(
        select(notify_fingerprints.c.item_key, notify_fingerprints.c.fingerprint).where(
            notify_fingerprints.c.user_id == user_id,
            notify_fingerprints.c.category == category,
        )
    ).all()
    return {row.item_key: row.fingerprint for row in rows}


def save_fingerprint(
    connection: Connection,
    user_id: UUID,
    category: str,
    item_key: bytes,
    fingerprint: bytes,
    now: datetime,
) -> None:
    """Record what was seen in an item. Call it only after the message about it
    was sent (or for the baseline), so a failed send is retried."""
    statement = insert(notify_fingerprints).values(
        user_id=user_id,
        category=category,
        item_key=item_key,
        fingerprint=fingerprint,
        seen_at=now,
    )
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[
                notify_fingerprints.c.user_id,
                notify_fingerprints.c.category,
                notify_fingerprints.c.item_key,
            ],
            set_={"fingerprint": fingerprint, "seen_at": now},
        )
    )


def forget_everything_seen(connection: Connection) -> int:
    """Delete every student's fingerprints and sent-log entries, so each check's
    next run is a silent baseline: the step that makes rotating `notifier-hmac-key`
    safe (T126, T111 F5). Without it every stored item would look new under the new
    key and every student would get a message about each. Returns the fingerprint
    rows deleted."""
    connection.execute(delete(notify_sent_log))
    return connection.execute(delete(notify_fingerprints)).rowcount


def delete_fingerprints(
    connection: Connection, user_id: UUID, category: str | None = None
) -> int:
    """Forget what was seen in `category` (default: every category)."""
    statement = delete(notify_fingerprints).where(
        notify_fingerprints.c.user_id == user_id
    )
    if category is not None:
        statement = statement.where(notify_fingerprints.c.category == category)
    return connection.execute(statement).rowcount


def delete_fingerprint_keys(
    connection: Connection,
    user_id: UUID,
    category: str,
    item_keys: Iterable[bytes],
) -> None:
    """Forget these items of `category` (feed rows the stored ID moved past)."""
    keys = list(item_keys)
    if not keys:
        return
    connection.execute(
        delete(notify_fingerprints).where(
            notify_fingerprints.c.user_id == user_id,
            notify_fingerprints.c.category == category,
            notify_fingerprints.c.item_key.in_(keys),
        )
    )


def get_seen_notification_id(connection: Connection, user_id: UUID) -> int | None:
    """The highest CMS notificationId seen in the student's feed, or `None`."""
    return connection.execute(
        select(notify_seen_feed.c.max_notification_id).where(
            notify_seen_feed.c.user_id == user_id
        )
    ).scalar_one_or_none()


def save_seen_notification_id(
    connection: Connection, user_id: UUID, notification_id: int, now: datetime
) -> None:
    """Record a feed item as seen. The stored ID never goes down."""
    statement = insert(notify_seen_feed).values(
        user_id=user_id, max_notification_id=notification_id, updated_at=now
    )
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=[notify_seen_feed.c.user_id],
            set_={
                "max_notification_id": func.greatest(
                    notify_seen_feed.c.max_notification_id,
                    statement.excluded.max_notification_id,
                ),
                "updated_at": now,
            },
        )
    )


# Sent log


def was_sent(connection: Connection, user_id: UUID, event_key: bytes) -> bool:
    return connection.execute(
        select(
            exists().where(
                notify_sent_log.c.user_id == user_id,
                notify_sent_log.c.event_key == event_key,
            )
        )
    ).scalar_one()


def record_sent(
    connection: Connection, user_id: UUID, event_key: bytes, now: datetime
) -> bool:
    """Record a sent message. False if it was already recorded."""
    sent = connection.execute(
        insert(notify_sent_log)
        .values(user_id=user_id, event_key=event_key, sent_at=now)
        .on_conflict_do_nothing(
            index_elements=[notify_sent_log.c.user_id, notify_sent_log.c.event_key]
        )
        .returning(notify_sent_log.c.event_key)
    ).first()
    return sent is not None


# Retention (the worker's hourly sweep)


def delete_old_sent_log(engine: Engine, now: datetime) -> int:
    """Delete `notify_sent_log` rows older than `SENT_LOG_RETENTION`. Returns how
    many were deleted."""
    with engine.begin() as connection:
        result = connection.execute(
            delete(notify_sent_log).where(
                notify_sent_log.c.sent_at < now - SENT_LOG_RETENTION
            )
        )
    return result.rowcount


@dataclass(frozen=True, slots=True)
class ExpiredCodes:
    codes: int
    """Link codes deleted."""
    copies: int
    """Pending notifications copies deleted with them."""


def delete_expired_link_codes(engine: Engine, now: datetime) -> ExpiredCodes:
    """Delete expired link codes, and the pending copy of each student left with
    none (P13: "if the code expires unused, the pending copy is deleted"). Their
    `notify_state` becomes `off`.

    A student still `pending` with a newer, unexpired code keeps their copy. Their
    `users` rows are locked before the codes are checked again, so a code added at
    the same time (with the state set in the same transaction) is seen.
    """
    with engine.begin() as connection:
        deleted = list(
            connection.execute(
                delete(telegram_link_codes)
                .where(telegram_link_codes.c.expires_at <= now)
                .returning(telegram_link_codes.c.user_id)
            ).scalars()
        )
        if not deleted:
            return ExpiredCodes(0, 0)
        codes, owners = len(deleted), set(deleted)
        pending = list(
            connection.execute(
                select(users.c.id)
                .where(
                    users.c.id.in_(owners), users.c.notify_state == NotifyState.PENDING
                )
                .order_by(users.c.id)
                .with_for_update()
            ).scalars()
        )
        if not pending:
            return ExpiredCodes(codes, 0)
        # A new statement, so it sees what committed while the rows were locked.
        abandoned = list(
            connection.execute(
                select(users.c.id).where(
                    users.c.id.in_(pending),
                    users.c.notify_state == NotifyState.PENDING,
                    ~exists().where(telegram_link_codes.c.user_id == users.c.id),
                )
            ).scalars()
        )
        if not abandoned:
            return ExpiredCodes(codes, 0)
        copies = connection.execute(
            delete(notifier_vault).where(notifier_vault.c.user_id.in_(abandoned))
        ).rowcount
        connection.execute(
            update(users)
            .where(users.c.id.in_(abandoned))
            .values(notify_state=NotifyState.OFF)
        )
    return ExpiredCodes(codes, copies)
