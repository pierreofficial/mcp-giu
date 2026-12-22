"""The shared rate budget's rules (T116), without a database."""

import asyncio
import logging
import math
from dataclasses import dataclass, field

import pytest
from sqlalchemy.exc import OperationalError

from giu_cms_mcp.cms.rate_budget import (
    FALLBACK_SECONDS,
    Priority,
    RateBudgetSettings,
    RateBudgetUnavailable,
    SharedRateBudget,
    background_retry_at,
    load_rate_budget_settings,
)
from giu_cms_mcp.cms.rate_limiter import (
    GlobalRateLimiter,
    SlotState,
    next_slot,
    slot_burst,
    take_slot,
)
from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.notify.service import BudgetReport

CAP = 5.0
BACKGROUND_CAP = 2.5
NOW = 1000.0
UNUSED = SlotState()


def retry_at(
    *,
    total: SlotState = UNUSED,
    live_sends: tuple[float, ...] = (),
    background: SlotState = UNUSED,
    now: float = NOW,
) -> float | None:
    return background_retry_at(
        total=total,
        live_sends=live_sends,
        background=background,
        now=now,
        per_second=CAP,
        background_per_second=BACKGROUND_CAP,
    )


def sent(times: list[float], per_second: float = CAP) -> SlotState:
    state = SlotState()
    for at in times:
        state = take_slot(state, at, per_second)
    return state


def test_background_may_send_while_nothing_else_does() -> None:
    assert retry_at() is None


def test_background_never_takes_a_slot_a_live_request_booked_ahead() -> None:
    # Five live slots used up the burst; the next one is booked ahead.
    live = [NOW - 0.9, NOW - 0.8, NOW - 0.7, NOW - 0.6, NOW - 0.5]
    total = sent(live)
    ahead = next_slot(total, NOW, CAP)
    assert ahead > NOW

    assert retry_at(total=total, live_sends=tuple(live)[-2:]) == ahead


def test_background_waits_while_live_requests_used_half_the_cap() -> None:
    live = (NOW - 0.5, NOW - 0.4, NOW - 0.3)
    total = sent(list(live))

    # Three live requests in the last second: half of 5 is 2.5, so no.
    assert retry_at(total=total, live_sends=live) == pytest.approx(NOW + 0.5)
    # Two: yes.
    assert retry_at(total=sent(list(live[1:])), live_sends=live[1:]) is None


def test_a_live_slot_booked_ahead_counts_as_used() -> None:
    live = (NOW - 0.5, NOW - 0.4, NOW + 0.1)

    assert retry_at(live_sends=live) == pytest.approx(NOW + 0.5)


def test_background_keeps_to_its_own_cap() -> None:
    mine = [NOW - 0.3, NOW - 0.2]
    # A cap of 2.5 keeps a burst and a window of 2.
    assert slot_burst(BACKGROUND_CAP) == 2

    assert retry_at(
        total=sent(mine), background=sent(mine, BACKGROUND_CAP)
    ) == pytest.approx(NOW + 0.7)


@dataclass
class Simulation:
    """One `rate_budget` row driven by `SharedRateBudget`'s rules, on a fake clock."""

    total: SlotState = UNUSED
    background: SlotState = UNUSED
    live_sends: tuple[float, ...] = ()
    live: list[float] = field(default_factory=list)
    other: list[float] = field(default_factory=list)
    live_waits: list[float] = field(default_factory=list)
    refused: int = 0

    def live_request(self, now: float) -> None:
        ready = next_slot(self.total, now, CAP)
        if ready - now > 2:
            self.refused += 1
            return
        self.total = take_slot(self.total, ready, CAP)
        self.live_sends = (*self.live_sends, ready)[-slot_burst(CAP) :]
        self.live.append(ready)
        self.live_waits.append(ready - now)

    def background_request(self, now: float) -> None:
        if retry_at(
            total=self.total,
            live_sends=self.live_sends,
            background=self.background,
            now=now,
        ):
            return
        self.total = take_slot(self.total, now, CAP)
        self.background = take_slot(self.background, now, BACKGROUND_CAP)
        self.other.append(now)

    def run(self, live_per_second: float, seconds: float = 60) -> None:
        # The notifier always has work and tries every 10 ms; live requests arrive
        # evenly.
        events = [(NOW + i / 100, "background") for i in range(int(seconds * 100))]
        if live_per_second:
            step = 1 / live_per_second
            events += [
                (NOW + i * step + 0.003, "live")
                for i in range(int(seconds * live_per_second))
            ]
        for at, kind in sorted(events):
            if kind == "live":
                self.live_request(at)
            else:
                self.background_request(at)


def most_in_one_second(times: list[float]) -> int:
    times = sorted(times)
    most = 0
    start = 0
    for end, at in enumerate(times):
        while at - times[start] >= 1 - 1e-9:
            start += 1
        most = max(most, end - start + 1)
    return most


@pytest.mark.parametrize("live_per_second", [0, 1, 2, 2.5, 3, 4, 4.5, 5])
def test_together_they_stay_within_the_cap_and_live_requests_come_first(
    live_per_second: float,
) -> None:
    simulation = Simulation()
    simulation.run(live_per_second)

    assert most_in_one_second(simulation.live + simulation.other) <= CAP
    assert most_in_one_second(simulation.other) <= math.floor(BACKGROUND_CAP)
    assert simulation.refused == 0
    assert max(simulation.live_waits, default=0) <= 1
    background_per_second = len(simulation.other) / 60
    if live_per_second >= 3:
        # Live requests use more than half the cap: the notifier only got its first
        # two, before any live request.
        assert len(simulation.other) == 2
    elif live_per_second > 2:
        # Some seconds hold three live requests.
        assert background_per_second >= 1.5
    else:
        # A cap of 2.5 lets 2 through a second.
        assert background_per_second >= 1.95


def test_live_requests_take_the_whole_cap_while_the_notifier_is_busy() -> None:
    simulation = Simulation()
    for i in range(200):
        simulation.background_request(NOW + i / 100)
    for i in range(10):
        simulation.live_request(NOW + 2 + i / 100)

    assert simulation.refused == 0
    assert most_in_one_second(simulation.live) == 5
    assert most_in_one_second(simulation.live + simulation.other) == 5


def test_the_settings_default_to_5_and_2_5_a_second() -> None:
    assert load_rate_budget_settings({}) == RateBudgetSettings(5, 5, 2.5, 2.5)
    assert load_rate_budget_settings(
        {"GIU_CMS_GLOBAL_RPS": "4", "NOTIFY_PORTAL_RPS": " 1.5 "}
    ) == RateBudgetSettings(4, 5, 2.5, 1.5)


@pytest.mark.parametrize("value", ["0", "-1", "fast", "inf", "nan"])
def test_a_bad_notifier_cap_is_refused_by_name(value: str) -> None:
    with pytest.raises(ConfigError, match="NOTIFY_CMS_RPS"):
        load_rate_budget_settings({"NOTIFY_CMS_RPS": value})


class FakeClock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> float:
        return self.now


class DownEngine:
    """An engine whose database never answers."""

    def __init__(self) -> None:
        self.attempts = 0

    def raw_connection(self) -> None:
        self.attempts += 1
        raise OperationalError("SELECT 1", None, Exception("password=hunter2 refused"))


def down_budget(
    clock: FakeClock, *, fallback: GlobalRateLimiter | None
) -> tuple[SharedRateBudget, DownEngine]:
    engine = DownEngine()
    budget = SharedRateBudget(
        engine,  # type: ignore[arg-type]
        upstream="cms",
        fallback=fallback,
        clock=clock,
        sleep=lambda _: None,
    )
    return budget, engine


def test_live_requests_fall_back_to_the_process_cap_while_the_database_is_down(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    fallback = GlobalRateLimiter(clock=clock)
    budget, engine = down_budget(clock, fallback=fallback)

    with caplog.at_level(logging.WARNING):
        waits = [budget.reserve() for _ in range(6)]

    # The process cap: five now, the sixth a second later.
    assert waits == [0, 0, 0, 0, 0, pytest.approx(1)]
    # One attempt, then the database is left alone for FALLBACK_SECONDS.
    assert engine.attempts == 1
    [record] = [r for r in caplog.records if r.message == "rate_budget_unavailable"]
    assert record.__dict__["upstream"] == "cms"
    assert record.__dict__["error"] == "OperationalError"
    assert "hunter2" not in caplog.text

    clock.now += FALLBACK_SECONDS
    budget.reserve()
    assert engine.attempts == 2


def test_background_requests_get_nothing_while_the_database_is_down() -> None:
    clock = FakeClock()
    budget, engine = down_budget(clock, fallback=GlobalRateLimiter(clock=clock))

    with pytest.raises(RateBudgetUnavailable):
        budget.acquire(priority=Priority.BACKGROUND)
    with pytest.raises(RateBudgetUnavailable):
        asyncio.run(budget.aacquire(priority=Priority.BACKGROUND))
    # Even after a live request fell back.
    budget.reserve()
    with pytest.raises(RateBudgetUnavailable):
        budget.acquire(priority=Priority.BACKGROUND)
    assert engine.attempts == 1


def test_without_a_fallback_live_requests_get_nothing_either() -> None:
    budget, _ = down_budget(FakeClock(), fallback=None)

    with pytest.raises(RateBudgetUnavailable):
        budget.acquire()


def test_the_notifier_logs_its_background_use_every_report(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    budget, _ = down_budget(clock, fallback=None)
    budget._count_background(slot=True, waited=False)
    budget._count_background(slot=True, waited=True)
    budget._count_background(slot=False, waited=True)
    budgets = {"cms.giu-uni.de": budget, "other": object()}
    report = BudgetReport(budgets, clock=clock)  # type: ignore[arg-type]

    clock.now += 60
    with caplog.at_level(logging.INFO):
        report.log()
        clock.now += 60
        report.log()

    lines = [r.__dict__ for r in caplog.records if r.message == "notify_budget"]
    assert [
        (line["upstream"], line["slots"], line["waited"], line["busy"])
        for line in lines
    ] == [("cms", 2, 1, 1), ("cms", 0, 0, 0)]
    assert lines[0]["window_seconds"] == 60
    assert lines[0]["background_rps"] == 2.5
