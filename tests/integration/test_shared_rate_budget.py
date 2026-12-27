"""The shared rate budget (T116) against the Postgres named by DATABASE_URL.

Two `SharedRateBudget`s on two engines stand for `web` and the notifier.
"""

import asyncio
import dataclasses
import logging
import math
import threading
import time
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from sqlalchemy import Engine, text

from giu_cms_mcp.cms import rate_budget
from giu_cms_mcp.cms.rate_budget import (
    BackgroundStats,
    Priority,
    RateBudgetBusy,
    RateBudgetUnavailable,
    SharedRateBudget,
    create_budget_engine,
)
from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter, RateLimitedError
from giu_cms_mcp.config import load_settings

RESET = (
    "UPDATE rate_budget SET tokens = NULL, tokens_at = NULL, sends = '{}',"
    " live_sends = '{}', background_tokens = NULL, background_tokens_at = NULL,"
    " background_sends = '{}', live_sent = 0, live_refused = 0, background_sent = 0"
)


@pytest.fixture
def engines(migrated_engine: Engine) -> Iterator[tuple[Engine, Engine]]:
    with migrated_engine.begin() as connection:
        connection.execute(text(RESET))
    web = create_budget_engine(load_settings())
    notifier = create_budget_engine(load_settings())
    # Connect now, so no test's timing includes it.
    for engine in (web, notifier):
        with engine.connect():
            pass
    yield web, notifier
    web.dispose()
    notifier.dispose()
    with migrated_engine.begin() as connection:
        connection.execute(text(RESET))


@pytest.fixture
def frozen_db_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pins the database clock each decision reads to its first reading.

    The waits are then the budget's own arithmetic, not that less the time the
    database took to answer the earlier requests (seconds on a slow CI runner).
    """
    first: list[float] = []
    read_row = rate_budget._row

    def frozen_row(values: Sequence[Any]) -> Any:
        row = read_row(values)
        first.append(row.now)
        return dataclasses.replace(row, now=first[0])

    monkeypatch.setattr(rate_budget, "_row", frozen_row)


def counters(engine: Engine, upstream: str = "cms") -> tuple[int, int, int]:
    with engine.connect() as connection:
        live_sent, live_refused, background_sent = connection.execute(
            text(
                "SELECT live_sent, live_refused, background_sent FROM rate_budget"
                " WHERE upstream = :upstream"
            ),
            {"upstream": upstream},
        ).one()
    return live_sent, live_refused, background_sent


def test_the_migration_seeds_one_row_per_upstream(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        upstreams = connection.execute(
            text("SELECT upstream FROM rate_budget ORDER BY upstream")
        ).scalars()
        assert list(upstreams) == ["cms", "portal"]


def test_live_requests_wait_up_to_2_seconds_then_are_refused(
    engines: tuple[Engine, Engine],
    frozen_db_clock: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    budget = SharedRateBudget(engines[0], upstream="cms")

    waits = [budget.reserve() for _ in range(15)]
    with caplog.at_level(logging.WARNING), pytest.raises(RateLimitedError):
        budget.reserve()

    # 5 a second: 5 now, 5 a second later, 5 two seconds later; the next would wait
    # 3 seconds, more than the 2 allowed.
    assert waits == pytest.approx([0] * 5 + [1] * 5 + [2] * 5, abs=1e-6)
    assert counters(engines[0]) == (15, 1, 0)
    # A tool call's request may wait longer (T158).
    assert budget.reserve(40) == pytest.approx(3, abs=1e-6)
    [record] = [r for r in caplog.records if r.message == "global_rate_limited"]
    assert record.__dict__["refused_total"] == 1


def test_the_upstreams_have_separate_budgets(engines: tuple[Engine, Engine]) -> None:
    cms = SharedRateBudget(engines[0], upstream="cms")
    portal = SharedRateBudget(engines[0], upstream="portal")

    for _ in range(5):
        cms.reserve()

    assert portal.reserve() == 0


def test_course_loading_takes_only_slots_students_dont_need(
    engines: tuple[Engine, Engine], frozen_db_clock: None
) -> None:
    async def main() -> None:
        budget = SharedRateBudget(engines[0], upstream="cms")

        taken = [await budget.atry_spare() for _ in range(5)]

        assert taken[:4] == [None] * 4
        assert taken[4] is not None and taken[4] > 0
        # The one it left goes to a student at once.
        assert budget.reserve() == 0

    asyncio.run(main())


def test_processes_share_one_cap(
    engines: tuple[Engine, Engine], frozen_db_clock: None
) -> None:
    budgets = [
        SharedRateBudget(engine, upstream="cms", max_wait=math.inf)
        for engine in engines
    ]
    waits: list[float] = []

    def book(budget: SharedRateBudget) -> None:
        for _ in range(5):
            waits.append(budget.reserve())

    threads = [threading.Thread(target=book, args=(b,)) for b in budgets * 2]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # 20 slots across two engines, all asked for at one moment: 5 now, then 5 a second.
    expected = [0] * 5 + [1] * 5 + [2] * 5 + [3] * 5
    assert sorted(waits) == pytest.approx(expected, abs=1e-6)


def test_a_slot_is_timed_once_the_row_lock_is_held(
    engines: tuple[Engine, Engine], migrated_engine: Engine
) -> None:
    budget = SharedRateBudget(engines[1], upstream="cms")
    for _ in range(4):
        budget.reserve()
    locked = threading.Event()
    released_at: list[float] = []

    def hold_the_lock() -> None:
        with migrated_engine.begin() as connection:
            connection.execute(
                text("SELECT 1 FROM rate_budget WHERE upstream = 'cms' FOR UPDATE")
            )
            locked.set()
            time.sleep(0.3)
            released_at.append(
                connection.execute(
                    text("SELECT extract(epoch FROM clock_timestamp())::float8")
                ).scalar_one()
            )

    holder = threading.Thread(target=hold_the_lock)
    holder.start()
    locked.wait()
    assert budget.reserve() == 0
    holder.join()

    with migrated_engine.connect() as connection:
        sends = connection.execute(
            text("SELECT sends FROM rate_budget WHERE upstream = 'cms'")
        ).scalar_one()
    assert sends[-1] >= released_at[0]


def test_live_requests_fall_back_when_the_row_stays_locked(
    engines: tuple[Engine, Engine], migrated_engine: Engine
) -> None:
    fallback = GlobalRateLimiter(per_second=5)
    budget = SharedRateBudget(engines[0], upstream="cms", fallback=fallback)
    background = SharedRateBudget(engines[1], upstream="cms")

    with migrated_engine.begin() as connection:
        connection.execute(
            text("SELECT 1 FROM rate_budget WHERE upstream = 'cms' FOR UPDATE")
        )
        start = time.monotonic()
        # The budget engine gives up after its 1-second lock timeout.
        assert budget.reserve() == 0
        assert 0.9 < time.monotonic() - start < 2
        # Background requests get nothing instead.
        with pytest.raises(RateBudgetUnavailable):
            background.acquire(priority=Priority.BACKGROUND, timeout=0)

    assert counters(engines[0]) == (0, 0, 0)


def test_background_requests_keep_to_their_own_cap(
    engines: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The database's clock moves only while a request sleeps, so the times don't
    # depend on how fast it answers.
    now = [1000.0]
    read_row = rate_budget._row
    monkeypatch.setattr(
        rate_budget,
        "_row",
        lambda values: dataclasses.replace(read_row(values), now=now[0]),
    )

    def sleep(seconds: float) -> None:
        now[0] += seconds

    budget = SharedRateBudget(
        engines[1], upstream="portal", clock=lambda: now[0], sleep=sleep
    )
    sent: list[float] = []

    for _ in range(5):
        budget.acquire(priority=Priority.BACKGROUND, timeout=5)
        sent.append(now[0])

    # 2.5 a second lets at most 2 through in any one second.
    assert all(b - a >= 1 for a, b in zip(sent, sent[2:], strict=False))
    assert counters(engines[1], "portal") == (0, 0, 5)
    # The bucket holds 2, so the later ones waited (T126 `notify_budget`), except the
    # fourth: by the time the third went, there was room for two.
    stats = budget.take_background_stats()
    assert (stats.slots, stats.waited, stats.busy) == (5, 2, 0)
    assert budget.take_background_stats() == BackgroundStats()


def test_background_requests_wait_while_live_ones_use_half_the_cap(
    engines: tuple[Engine, Engine],
) -> None:
    web = SharedRateBudget(engines[0], upstream="cms")
    notifier = SharedRateBudget(engines[1], upstream="cms")
    for _ in range(3):
        web.reserve()

    with pytest.raises(RateBudgetBusy):
        notifier.acquire(priority=Priority.BACKGROUND, timeout=0.3)

    # A second later the live requests have left the window.
    notifier.acquire(priority=Priority.BACKGROUND, timeout=2)
    assert counters(engines[0]) == (3, 0, 1)
    assert notifier.take_background_stats() == BackgroundStats(
        slots=1, waited=1, busy=1
    )
    assert web.take_background_stats() == BackgroundStats()


def test_live_requests_still_get_the_rest_of_the_cap_after_background_ones(
    engines: tuple[Engine, Engine], frozen_db_clock: None
) -> None:
    web = SharedRateBudget(engines[0], upstream="cms")
    notifier = SharedRateBudget(engines[1], upstream="cms")
    for _ in range(2):
        notifier.acquire(priority=Priority.BACKGROUND, timeout=0)

    waits = [web.reserve() for _ in range(4)]

    assert waits == pytest.approx([0, 0, 0, 1], abs=1e-6)


def test_aacquire_takes_a_live_slot_by_default(
    engines: tuple[Engine, Engine],
) -> None:
    budget = SharedRateBudget(engines[0], upstream="cms")

    async def acquire_both() -> None:
        await budget.aacquire()
        await budget.aacquire(priority=Priority.BACKGROUND, timeout=1)

    asyncio.run(acquire_both())

    assert counters(engines[0]) == (1, 0, 1)
    assert budget.take_background_stats() == BackgroundStats(slots=1)
