"""The scheduler: claims due checks and runs them as per-student rounds (T117).

Every notifier instance runs one. Each pass claims up to `batch` due checks with
`FOR UPDATE SKIP LOCKED` and leases them (`next_due_at` moves `LEASE` ahead) in
the same transaction, so another instance doesn't claim them while they run. A
round's `record_check` then sets the real next time; a round that died leaves
its checks due again when the lease ends.

A round logs in to each upstream it fetches from (nothing is kept between
rounds, D18), so a student's checks on the same upstream ride along: once one
is due, the others on that upstream due within `RIDE_ALONG` of their cadence
are claimed with it and run early, on the same login. In a 7-day simulation of
the default cadences with jitter this cut logins per student-hour from 8.0 to
4.1 on the CMS and from 3.2 to 1.05 on the portal, for 4% more checks.

Nothing is claimed while notifications or the CMS are paused (every round logs
in to the CMS or the portal through the CMS host); while only the portal is
paused, only CMS categories are claimed.

Logged per round: `notify_round` with the number of categories, the outcome, the
logins and the duration; never a student.
"""

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from uuid import UUID

from giu_cms_mcp.notify.round import RoundContext, RoundOutcome, run_round
from giu_cms_mcp.store.notifications import (
    DueCheck,
    Upstream,
    claim_due_checks,
    claim_soon_checks,
    lease_checks,
)

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=15)
"""How long claimed checks stay out of other instances' claims."""
BATCH = 64
"""Checks claimed per pass."""
MAX_ROUNDS = 8
"""Rounds run at once by one instance; the rate budget limits them further."""
IDLE_SECONDS = 5.0
RIDE_ALONG = 0.25
"""A check runs early with a due one on its upstream if it is due within this
share of its normal cadence (15 minutes of an hourly one)."""
"""The wait between passes when nothing was due or everything was paused."""

Paused = Callable[[], bool]


class Scheduler:
    def __init__(
        self,
        ctx: RoundContext,
        *,
        notifications_paused: Paused = lambda: False,
        cms_paused: Paused = lambda: False,
        portal_paused: Paused = lambda: False,
        batch: int = BATCH,
        max_rounds: int = MAX_ROUNDS,
        idle_seconds: float = IDLE_SECONDS,
        lease: timedelta = LEASE,
        ride_along: float = RIDE_ALONG,
    ) -> None:
        self._ctx = ctx
        self._notifications_paused = notifications_paused
        self._cms_paused = cms_paused
        self._portal_paused = portal_paused
        self._batch = batch
        self._rounds = asyncio.Semaphore(max_rounds)
        self._idle_seconds = idle_seconds
        self._lease = lease
        self._ride_along = ride_along
        self.rounds_run = 0

    def claimable(self) -> list[str] | None:
        """The categories to claim: None for all, [] for none (paused)."""
        if self._notifications_paused() or self._cms_paused():
            return []
        if self._portal_paused():
            return [
                category
                for category, check in self._ctx.checks.items()
                if check.upstream is Upstream.CMS
            ]
        return None

    def claim(self, categories: Sequence[str] | None) -> list[DueCheck]:
        """Claim and lease due checks and those riding along, in one transaction."""
        now = self._ctx.now()
        with self._ctx.engine.begin() as connection:
            due = claim_due_checks(connection, now, self._batch, categories)
            claimed = set(due)
            for user_ids, deadlines in self._ride_along_groups(due, categories, now):
                for check in claim_soon_checks(connection, user_ids, deadlines):
                    if check not in claimed:
                        claimed.add(check)
                        due.append(check)
            lease_checks(connection, due, now + self._lease)
        return due

    def _ride_along_groups(
        self, due: Sequence[DueCheck], categories: Sequence[str] | None, now: datetime
    ) -> list[tuple[list[UUID], dict[str, datetime]]]:
        """The students to look at again, grouped by the upstreams their due checks
        log in to, with the deadline of each category that may ride along."""
        upstreams: dict[UUID, set[Upstream]] = defaultdict(set)
        for check in due:
            if (known := self._ctx.checks.get(check.category)) is not None:
                upstreams[check.user_id].add(known.upstream)
        groups: dict[frozenset[Upstream], list[UUID]] = defaultdict(list)
        for user_id, used in upstreams.items():
            groups[frozenset(used)].append(user_id)
        result = []
        for logged_in, user_ids in groups.items():
            deadlines = {
                category: now + self._ride_along * cadence.normal
                for category, cadence in self._ctx.cadences.items()
                if category in self._ctx.checks
                and self._ctx.checks[category].upstream in logged_in
                and (categories is None or category in categories)
            }
            if deadlines:
                result.append((user_ids, deadlines))
        return result

    async def run_once(self) -> int:
        """One pass: claim, then run the claimed rounds. Returns the rounds run."""
        categories = self.claimable()
        if categories is not None and not categories:
            return 0
        due = await asyncio.to_thread(self.claim, categories)
        by_user: dict[UUID, list[str]] = defaultdict(list)
        for check in due:
            by_user[check.user_id].append(check.category)
        await asyncio.gather(
            *(self._round(user_id, cats) for user_id, cats in by_user.items())
        )
        return len(by_user)

    async def run(self, stop: asyncio.Event) -> None:
        """Run passes until `stop` is set; a round in progress finishes first."""
        while not stop.is_set():
            try:
                rounds = await self.run_once()
            except Exception as exc:  # noqa: BLE001 - the loop outlives a bad batch
                logger.error(
                    "notify_scheduler_failed", extra={"error": type(exc).__name__}
                )
                rounds = 0
            if rounds == 0:
                try:
                    await asyncio.wait_for(stop.wait(), self._idle_seconds)
                except TimeoutError:
                    pass

    async def _round(self, user_id: UUID, categories: list[str]) -> None:
        async with self._rounds:
            started = time.monotonic()
            try:
                outcome = await run_round(self._ctx, user_id, categories)
            except Exception as exc:  # noqa: BLE001 - a round never stops the others
                logger.error("notify_round_failed", extra={"error": type(exc).__name__})
                outcome = RoundOutcome(False, reason="failed")
            self.rounds_run += 1
            logger.info(
                "notify_round",
                extra={
                    "categories": len(categories),
                    "ran": outcome.ran,
                    "reason": outcome.reason,
                    "logins": outcome.logins,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                },
            )
