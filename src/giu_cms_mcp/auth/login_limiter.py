"""The login attempt limiter (T055, P07 R10, docs/engineering/security.md#login-page-protection).

`PostgresLoginLimiter` is the login page's `LoginLimiter` (T053). Before the page
sends the one CMS login of an attempt, `retry_after` checks, from `login_attempts`:

- **per username:** at most `MAX_FAILURES_PER_USERNAME` (5) failed attempts in
  `USERNAME_WINDOW` (15 minutes), and after each failure an escalating delay
  (`FAILURE_DELAYS`: 1, 2, 4, then 8 seconds) before the next attempt. Failures
  count since the username's last successful sign-in: a success proves the password,
  as it resets the Active Directory bad-password count;
- **per client IP:** at most `MAX_ATTEMPTS_PER_IP` (20) attempts in `IP_WINDOW`
  (1 hour), whatever their outcome or username, counted by `ip_bucket` (IPv6 per
  /64, the block one client usually holds).

A blocked attempt gets the wait in seconds and never reaches the CMS. The delay is
returned, not slept, so no connection is held open while the student waits.

An allowed attempt is stored as `pending` in the same transaction as the check, and
`record` later sets its outcome. A pending attempt counts as a failure, so concurrent
attempts for one username can't all pass the check before any of them is recorded.
The check runs under transaction-level advisory locks on the username and IP keys,
so concurrent checks for the same username or IP run one at a time. A pending
attempt whose outcome is never recorded (the process stopped mid-login) counts as a
failure until it expires.

Only keyed hashes of the username and IP are stored (`KeyedHasher`), and nothing
here logs either. Rows older than the longest window (1 hour) are deleted.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, Engine, func, select, update

from giu_cms_mcp.auth.vault import KeyedHasher
from giu_cms_mcp.store.login_attempts import (
    delete_login_attempts_before,
    login_attempts,
)
from giu_cms_mcp.web.client_ip import ip_bucket
from giu_cms_mcp.web.login import LoginAttempt, LoginOutcome

logger = logging.getLogger(__name__)

Clock = Callable[[], float]

MAX_FAILURES_PER_USERNAME = 5
USERNAME_WINDOW = timedelta(minutes=15)
MAX_ATTEMPTS_PER_IP = 20
IP_WINDOW = timedelta(hours=1)
FAILURE_DELAYS = (
    timedelta(seconds=1),
    timedelta(seconds=2),
    timedelta(seconds=4),
    timedelta(seconds=8),
)
"""The wait after the 1st, 2nd, 3rd and 4th failure; the 5th blocks the username."""
RETENTION = max(USERNAME_WINDOW, IP_WINDOW)
PRUNE_INTERVAL = timedelta(minutes=1)

PENDING = "pending"
_FAILED = (PENDING, LoginOutcome.WRONG_CREDENTIALS.value)


def _lock_id(key: bytes) -> int:
    return int.from_bytes(key[:8], "big", signed=True)


class PostgresLoginLimiter:
    """Limits login attempts per username and per IP, in `login_attempts`."""

    def __init__(
        self,
        engine: Engine,
        hasher: KeyedHasher,
        *,
        clock: Clock = time.time,
    ) -> None:
        self._engine = engine
        self._hasher = hasher
        self._clock = clock
        self._last_prune = float("-inf")

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), UTC)

    def _keys(self, attempt: LoginAttempt) -> tuple[bytes, bytes]:
        return (
            self._hasher.username_key(attempt.username),
            self._hasher.ip_key(ip_bucket(attempt.client_ip)),
        )

    async def retry_after(self, attempt: LoginAttempt) -> float | None:
        """Seconds until this attempt is allowed, or `None` if it may go ahead.

        An allowed attempt is stored as pending until `record`.
        """
        username_key, ip_key = self._keys(attempt)

        def check() -> tuple[float | None, str | None]:
            now = self._now()
            with self._engine.begin() as connection:
                for lock in sorted({_lock_id(username_key), _lock_id(ip_key)}):
                    connection.execute(select(func.pg_advisory_xact_lock(lock)))
                waits = [
                    ("username", self._username_wait(connection, username_key, now)),
                    ("ip", self._ip_wait(connection, ip_key, now)),
                ]
                limit, wait = max(waits, key=lambda w: w[1])
                if wait > timedelta(0):
                    return wait.total_seconds(), limit
                connection.execute(
                    login_attempts.insert().values(
                        username_key=username_key,
                        ip_key=ip_key,
                        at=now,
                        outcome=PENDING,
                    )
                )
            return None, None

        wait, limit = await asyncio.to_thread(check)
        if wait is not None:
            logger.info("login_limit_reached", extra={"limit": limit})
        return wait

    def _username_wait(
        self, connection: Connection, username_key: bytes, now: datetime
    ) -> timedelta:
        rows = connection.execute(
            select(login_attempts.c.at, login_attempts.c.outcome)
            .where(
                login_attempts.c.username_key == username_key,
                login_attempts.c.at > now - USERNAME_WINDOW,
            )
            .order_by(login_attempts.c.at.desc(), login_attempts.c.id.desc())
        ).all()
        failures: list[datetime] = []
        for row in rows:
            if row.outcome == LoginOutcome.SUCCEEDED:
                break
            if row.outcome in _FAILED:
                failures.append(row.at)
        if len(failures) >= MAX_FAILURES_PER_USERNAME:
            # Allowed again once all but MAX - 1 of them have left the window.
            oldest = failures[MAX_FAILURES_PER_USERNAME - 1]
            return oldest + USERNAME_WINDOW - now
        if failures:
            return failures[0] + FAILURE_DELAYS[len(failures) - 1] - now
        return timedelta(0)

    def _ip_wait(
        self, connection: Connection, ip_key: bytes, now: datetime
    ) -> timedelta:
        times: list[datetime] = list(
            connection.execute(
                select(login_attempts.c.at)
                .where(
                    login_attempts.c.ip_key == ip_key,
                    login_attempts.c.at > now - IP_WINDOW,
                )
                .order_by(login_attempts.c.at.desc())
                .limit(MAX_ATTEMPTS_PER_IP)
            )
            .scalars()
            .all()
        )
        if len(times) < MAX_ATTEMPTS_PER_IP:
            return timedelta(0)
        return times[-1] + IP_WINDOW - now

    async def record(self, attempt: LoginAttempt, outcome: LoginOutcome) -> None:
        """Set the outcome of an attempt `retry_after` let through.

        Its time becomes now, so the delay after a failure counts from when the CMS
        answered.
        """
        username_key, ip_key = self._keys(attempt)

        def store() -> None:
            now = self._now()
            pending = (
                select(login_attempts.c.id)
                .where(
                    login_attempts.c.username_key == username_key,
                    login_attempts.c.ip_key == ip_key,
                    login_attempts.c.outcome == PENDING,
                )
                .order_by(login_attempts.c.at)
                .limit(1)
                .scalar_subquery()
            )
            with self._engine.begin() as connection:
                updated = connection.execute(
                    update(login_attempts)
                    .where(login_attempts.c.id == pending)
                    .values(outcome=outcome.value, at=now)
                ).rowcount
                if not updated:
                    # Not let through by `retry_after` (or already pruned): count it.
                    connection.execute(
                        login_attempts.insert().values(
                            username_key=username_key,
                            ip_key=ip_key,
                            at=now,
                            outcome=outcome.value,
                        )
                    )

        await asyncio.to_thread(store)
        await self._prune_now_and_then()

    async def _prune_now_and_then(self) -> None:
        now = self._clock()
        if now - self._last_prune < PRUNE_INTERVAL.total_seconds():
            return
        self._last_prune = now
        try:
            await self.prune()
        except Exception:  # pruning is retried on a later attempt
            logger.warning("login_attempts_prune_failed", exc_info=True)

    async def prune(self) -> int:
        """Delete attempts older than the longest window; returns how many."""
        cutoff = self._now() - RETENTION
        return await asyncio.to_thread(
            delete_login_attempts_before, self._engine, cutoff
        )
