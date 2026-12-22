"""The password expiry estimate (T123, P13 R24-R28, D18 decision 2).

GIU passwords last about a month. The server never sees a password change; it
infers one: the first sign-in after a CMS or portal 401 means the student changed
the password, and `users.password_changed_at` is then their last successful login
before that 401 (`store.notifications.record_sign_in`). The estimate is that date
plus the cycle (`PASSWORD_CYCLE_DAYS`, 30 by default).

There is no estimate before the first observed change, nor once it is stale: a
whole cycle past the estimated expiry without another 401 means the guess was
wrong (the student changed it early, or the cycle is longer), so nothing is said
until the next change (R28).

`PasswordNotes` adds the R27 note to AI tool replies in hosted mode, at most once
an hour per connection (T123 Q3); the rest is pure.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine

from giu_cms_mcp.config import PasswordCycle
from giu_cms_mcp.store.notifications import get_auth_health


@dataclass(frozen=True)
class ExpiryEstimate:
    """When the student's password probably expires, as of `now`."""

    expires_at: datetime
    days_left: int
    """Whole days until `expires_at`, rounded up; 0 once it has passed."""


def estimate_expiry(
    password_changed_at: datetime | None, cycle: PasswordCycle, now: datetime
) -> ExpiryEstimate | None:
    """The estimate, or None with no observed change or a stale one (R28)."""
    if password_changed_at is None:
        return None
    length = timedelta(days=cycle.cycle_days)
    expires_at = password_changed_at + length
    if now > expires_at + length:
        return None
    remaining = (expires_at - now).total_seconds()
    days_left = max(0, math.ceil(remaining / 86400))
    return ExpiryEstimate(expires_at=expires_at, days_left=days_left)


def note_due(estimate: ExpiryEstimate | None, cycle: PasswordCycle) -> bool:
    """Whether AI replies carry the R27 note: expiry within `note_days`, not past."""
    return estimate is not None and 0 < estimate.days_left <= cycle.note_days


def expiry_note(days_left: int) -> str:
    """The note added to tool replies (P13 R27). No other student data in it."""
    return (
        "Note: your university password probably expires within about "
        f"{days_left} {'day' if days_left == 1 else 'days'}. "
        "Change it from a university PC."
    )


NOTE_INTERVAL = 3600.0
"""T123 Q3: the note is added at most once an hour per connection."""
NOTE_RECHECK = 600.0
"""A connection with no note due is looked up again after this many seconds."""
MAX_TRACKED = 10_000
"""Above this many connections tracked, those whose wait is over are dropped."""


class PasswordNotes:
    """The R27 note for tool replies (T123 step 4).

    `note(user_id, connection)` is the note if the student's estimate is within
    `note_days` and the connection had none in the last hour, else None. The
    estimate is read again at most every `NOTE_RECHECK` seconds per connection,
    so most tool calls don't touch the database. Kept in memory: a restart can
    show the note again once.
    """

    def __init__(
        self,
        read_changed_at: Callable[[UUID], datetime | None],
        cycle: PasswordCycle,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(tz=UTC),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._read = read_changed_at
        self._cycle = cycle
        self._now = now
        self._clock = clock
        self._next: dict[str, float] = {}

    @classmethod
    def from_engine(cls, engine: Engine, cycle: PasswordCycle) -> "PasswordNotes":
        def read(user_id: UUID) -> datetime | None:
            with engine.connect() as connection:
                health = get_auth_health(connection, user_id)
            return None if health is None else health.password_changed_at

        return cls(read, cycle)

    def note(self, user_id: str, connection: str) -> str | None:
        at = self._clock()
        if self._next.get(connection, 0.0) > at:
            return None
        self._prune(at)
        estimate = estimate_expiry(self._read(UUID(user_id)), self._cycle, self._now())
        if estimate is None or not note_due(estimate, self._cycle):
            self._next[connection] = at + NOTE_RECHECK
            return None
        self._next[connection] = at + NOTE_INTERVAL
        return expiry_note(estimate.days_left)

    def _prune(self, at: float) -> None:
        if len(self._next) >= MAX_TRACKED:
            self._next = {key: due for key, due in self._next.items() if due > at}
