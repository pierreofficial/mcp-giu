"""The check framework: what was seen, what changed, what to send (T117, P13 R18-R19).

A check (T118-T121) reads one category's pages and returns `Item`s. Each has a
stable identity (`key`), the parts whose change is news (`seen`) and its message.
Only HMAC values are stored (`NotifyHasher`, D18 decision 4): the item key and a
fingerprint of what was seen. `evaluate` compares them with what was stored:

- the first check of a category is a silent baseline: everything is recorded,
  nothing is sent (R18);
- a new key or a changed fingerprint is news, unless its event is already in the
  sent log (then only the fingerprint is caught up) or already queued;
- more than `SUMMARY_THRESHOLD` news items go as one summary (R19), unless the
  check builds its own messages (`grouping_for`).

Feed rows (items with a `feed_id`, T118, D18 decision 7) are news only above the
highest notificationId stored in `notify_seen_feed`, so an older row that slides
into the feed's window is never news. The baseline stores the highest one; after
that each check moves it up past the rows whose message was sent (their
fingerprints, which kept them from being sent twice until then, are dropped),
never past one still to send. The table has one row per student: only one
category may use it.

Fingerprints and sent-log rows of news are written only after Telegram accepted
the message (`record_delivery`), so a failed or lost send is found again by the
next check. Messages are never stored (T111 F6).

A grade check's item may carry its `value` (T136): it is only ever put in the
message, for a student who sent `/grades on` (`group_grades`); it is never hashed
apart from `seen`, stored, logged or shown in a repr.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Protocol
from uuid import UUID

from sqlalchemy import Connection, Engine

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.messages import (
    GRADE_VALUE_CATEGORIES,
    SUMMARY_THRESHOLD,
    Line,
    grades_summary,
    summary,
    with_grade_hint,
    with_grade_value,
)
from giu_cms_mcp.notify.telegram import Entities
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.store.notifications import (
    RunResult,
    Upstream,
    delete_fingerprint_keys,
    get_fingerprints,
    get_seen_notification_id,
    record_sent,
    save_fingerprint,
    save_seen_notification_id,
    was_sent,
)


@dataclass(frozen=True)
class Item:
    """One thing a check found, e.g. one exam seat or one announcement."""

    key: tuple[str, ...]
    """What identifies the item across checks, e.g. (course, exam)."""
    seen: tuple[str, ...]
    """What, when it changes, is news, e.g. (date, room, seat)."""
    message: str
    """The message for this item alone, from `notify.messages`."""
    course: str = ""
    """The course, as "Name (CODE)", for the lists of several items."""
    label: str = ""
    """The item in one line without its course, for those lists, e.g. "New content:
    Lab 6" (T141); display only, never part of `key` or `seen`."""
    value_name: str = ""
    """What `value` is the grade of, e.g. "Quiz 3" (T141)."""
    event: tuple[str, ...] | None = None
    """What identifies the event in the sent log; default `key` + `seen`."""
    silent: bool = False
    """A state to record, never news: a change is saved, not sent (e.g. the
    transcript unlocking, so its next lock is news again)."""
    feed_id: int | None = None
    """A CMS notificationId, for the feed check only (T118): see `evaluate`."""
    value: str | None = field(default=None, repr=False)
    """The grade, e.g. "8/10", for `GRADE_VALUE_CATEGORIES` only (T136): sent
    only to a student who turned on /grades, never stored or logged."""


class Sessions(Protocol):
    """The round's logged-in clients, opened on first use (one login each)."""

    async def cms(self) -> CmsClient: ...

    async def portal(self) -> PortalClient: ...


class Check(Protocol):
    """One notification category.

    A check may also have a `group(news) -> list[Outgoing]` method to build its
    own messages (`grouping_for`); without one, `group_messages` is used.

    It may also have an `async details(sessions, student, items) -> Sequence[Item]`
    method (`details_for`, T119): called after `evaluate` with only the items that
    are news and about to be sent, so a page it needs for the message is read only
    then. It returns them with their messages; one it leaves out keeps the message
    `fetch` gave it. It raises the clients' errors as `fetch` does.
    """

    category: str
    upstream: Upstream

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        """Read the category's pages. Raises the clients' errors as they are."""
        ...


@dataclass(frozen=True)
class News:
    """One news item, ready to send."""

    item_key: bytes
    fingerprint: bytes
    event_key: bytes
    message: str
    course: str
    changed: bool = False
    """True when the item was seen before with something else (not a new item)."""
    key: tuple[str, ...] = ()
    """The item's `Item.key`, so its `details` can be read (T119)."""
    value: str | None = field(default=None, repr=False)
    """The item's `Item.value` (T136)."""
    label: str = ""
    """The item's `Item.label`."""
    value_name: str = ""
    """The item's `Item.value_name`."""

    @property
    def line(self) -> Line:
        """The item in a list of several, never with its grade."""
        return Line(self.course, self.label or self.message)

    @property
    def grade_line(self) -> Line:
        """The item in a list of grades only (`grades_summary`)."""
        return Line(self.course, self.value_name, self.value)


@dataclass
class Evaluation:
    result: RunResult
    news: list[News] = field(default_factory=list)
    """Items to send, not in the sent log."""
    changed: int = 0
    """How many items were new or changed (news, sent or not)."""


BASELINE_MARK = ("\x00baseline",)
"""The key of a marker item saved with every baseline, so a category whose
baseline found nothing still counts as baselined (no item can have this key)."""


def evaluate(
    connection: Connection,
    hasher: NotifyHasher,
    user_id: UUID,
    category: str,
    items: Sequence[Item],
    *,
    now: datetime,
) -> Evaluation:
    """Compare `items` with what was stored. Writes only the baseline and the
    fingerprints of events already in the sent log; news is returned to send.

    The category is baselined when it has stored fingerprints (the baseline
    always stores `BASELINE_MARK`), whatever its last result was.
    """
    stored = get_fingerprints(connection, user_id, category)
    baseline = not stored
    evaluation = Evaluation(RunResult.BASELINE if baseline else RunResult.OK)
    if baseline:
        mark = hasher.item_key(user_id, category, BASELINE_MARK)
        save_fingerprint(
            connection,
            user_id,
            category,
            mark,
            hasher.fingerprint(user_id, category, BASELINE_MARK, ()),
            now,
        )
    feed = [item.feed_id for item in items if item.feed_id is not None]
    if feed:
        seen_id = get_seen_notification_id(connection, user_id)
        if baseline:
            save_seen_notification_id(connection, user_id, max(feed), now)
        items = [
            item
            for item in items
            if item.feed_id is None
            or not (baseline or (seen_id is not None and item.feed_id <= seen_id))
        ]
    for item in items:
        item_key = hasher.item_key(user_id, category, item.key)
        fingerprint = hasher.fingerprint(user_id, category, item.key, item.seen)
        if stored.get(item_key) == fingerprint:
            continue
        if baseline or item.silent:
            save_fingerprint(connection, user_id, category, item_key, fingerprint, now)
            continue
        evaluation.changed += 1
        event = item.event if item.event is not None else (*item.key, *item.seen)
        event_key = hasher.event_key(user_id, category, event)
        if was_sent(connection, user_id, event_key):
            save_fingerprint(connection, user_id, category, item_key, fingerprint, now)
            continue
        evaluation.news.append(
            News(
                item_key,
                fingerprint,
                event_key,
                item.message,
                item.course,
                changed=item_key in stored,
                key=item.key,
                value=item.value,
                label=item.label,
                value_name=item.value_name,
            )
        )
    if feed and not baseline:
        _advance_seen_feed(
            connection, hasher, user_id, category, items, evaluation, now
        )
    return evaluation


def _advance_seen_feed(
    connection: Connection,
    hasher: NotifyHasher,
    user_id: UUID,
    category: str,
    items: Sequence[Item],
    evaluation: Evaluation,
    now: datetime,
) -> None:
    """Move the stored notificationId up past the feed rows already sent, oldest
    first, stopping at the first row still to send; drop their fingerprints."""
    pending = {news.item_key for news in evaluation.news}
    done: list[tuple[int, bytes]] = []
    rows = sorted(
        (item for item in items if item.feed_id is not None),
        key=lambda item: item.feed_id or 0,
    )
    for item in rows:
        item_key = hasher.item_key(user_id, category, item.key)
        if item_key in pending:
            break
        done.append((item.feed_id or 0, item_key))
    if done:
        save_seen_notification_id(connection, user_id, done[-1][0], now)
        delete_fingerprint_keys(
            connection, user_id, category, [item_key for _, item_key in done]
        )


@dataclass(frozen=True)
class Outgoing:
    """One message and the news it covers."""

    text: str
    news: tuple[News, ...]
    entities: Entities = ()
    """Formatting of parts of `text`: a grade value's spoiler (T136)."""


def group_messages(news: Sequence[News]) -> list[Outgoing]:
    """One message per item, or one summary above `SUMMARY_THRESHOLD` (R19)."""
    if len(news) > SUMMARY_THRESHOLD:
        return [Outgoing(summary([item.line for item in news]), tuple(news))]
    return [Outgoing(item.message, (item,)) for item in news]


def group_grades(news: Sequence[News], *, show_values: bool) -> list[Outgoing]:
    """Midterm and course grade messages (T121, T136): one per grade; above
    `SUMMARY_THRESHOLD`, one message with a line per grade. With `show_values`
    (the student sent /grades on and has grade access) each value is a spoiler;
    without, each message ends with `GRADE_VALUES_HINT`."""
    if len(news) > SUMMARY_THRESHOLD:
        text, entities = grades_summary(
            [item.grade_line for item in news], show_values=show_values
        )
        return [Outgoing(text, tuple(news), entities)]
    if not show_values:
        return [Outgoing(with_grade_hint(item.message), (item,)) for item in news]
    outgoing = []
    for item in news:
        text, entities = with_grade_value(item.message, item.value_name, item.value)
        outgoing.append(Outgoing(text, (item,), entities))
    return outgoing


Grouping = Callable[[Sequence[News]], list[Outgoing]]


def grouping_for(check: Check, *, show_values: bool = False) -> Grouping:
    """How `check`'s news becomes messages: `group_grades` for the categories that
    may show a grade (T136); else its own `group(news)` method if it has one (e.g.
    the exam seats' one message with a block per exam, T120), else
    `group_messages`."""
    if check.category in GRADE_VALUE_CATEGORIES:
        return partial(group_grades, show_values=show_values)
    group = getattr(check, "group", None)
    return group if callable(group) else group_messages


@dataclass(frozen=True)
class Student:
    """Whom a round checks for, given to a check's `details` (T119)."""

    user_id: UUID
    engine: Engine
    now: Callable[[], datetime]


class Details(Protocol):
    async def __call__(
        self, sessions: Sessions, student: Student, items: Sequence[Item]
    ) -> Sequence[Item]: ...


def details_for(check: Check) -> Details | None:
    """`check`'s `details` method, or `None` when its messages come from `fetch`."""
    details = getattr(check, "details", None)
    return details if callable(details) else None


def record_delivery(
    engine: Engine,
    user_id: UUID,
    category: str,
    news: Sequence[News],
    now: Callable[[], datetime],
) -> None:
    """After a send: save the fingerprints and sent-log rows, in one transaction."""
    at = now()
    with engine.begin() as connection:
        for item in news:
            save_fingerprint(
                connection, user_id, category, item.item_key, item.fingerprint, at
            )
            record_sent(connection, user_id, item.event_key, at)


OnSent = Callable[[], Awaitable[None]]
