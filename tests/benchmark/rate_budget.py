"""What the global cap adds to each live request (T116): time to take a slot.

Times `reserve()` at the real cap (5 a second) with no limit on the wait and no
sleeping: every call books a slot further ahead, so the number is the limiter's own
cost, with its state the size it is in production. In-process (`GlobalRateLimiter`)
or the shared budget in Postgres (`SharedRateBudget`, which needs `DATABASE_URL`,
migrated; it uses the `cms` row and resets it before and after). One thread, then
several threads at once (they queue on the budget's row lock), then `aacquire()` on
an event loop, the way `SessionPool` takes a CMS slot. Don't run it against a
database a server is using.

    uv run python tests/benchmark/rate_budget.py [--budget in-process|shared]
"""

import argparse
import asyncio
import math
import os
import statistics
import sys
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

RATE = 5.0


async def _no_sleep(_: float) -> None:
    return None


def percentiles(samples: Sequence[float]) -> str:
    ordered = sorted(samples)

    def at(fraction: float) -> float:
        return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))] * 1e6

    return (
        f"n {len(ordered)}, p50 {at(0.50):.0f} us, p95 {at(0.95):.0f} us, "
        f"p99 {at(0.99):.0f} us, mean {statistics.fmean(ordered) * 1e6:.0f} us"
    )


def timed(reserve: Callable[[], float], count: int) -> list[float]:
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        reserve()
        samples.append(time.perf_counter() - start)
    return samples


def make_budget(budget: str) -> Any:
    if budget == "in-process":
        from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter

        return GlobalRateLimiter(
            per_second=RATE, max_wait=math.inf, async_sleep=_no_sleep
        )

    from giu_cms_mcp.cms.rate_budget import SharedRateBudget, create_budget_engine
    from giu_cms_mcp.config import load_settings

    if not os.environ.get("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL (docs/engineering/dev-setup.md).")
    settings = load_settings()
    engine = create_budget_engine(settings)
    reset_cms_row(engine)
    return SharedRateBudget(
        engine,
        upstream="cms",
        per_second=RATE,
        max_wait=math.inf,
        async_sleep=_no_sleep,
    )


def reset_cms_row(engine: Any) -> None:
    from sqlalchemy import text

    with engine.connect() as connection:
        connection.execute(
            text(
                "UPDATE rate_budget SET tokens = NULL, tokens_at = NULL, sends = '{}',"
                " live_sends = '{}' WHERE upstream = 'cms'"
            )
        )


async def timed_async(budget: Any, count: int) -> list[float]:
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        await budget.aacquire()
        samples.append(time.perf_counter() - start)
    return samples


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--budget",
        choices=("in-process", "shared"),
        default="shared",
    )
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--threads", type=int, default=8)
    args = parser.parse_args(argv)
    budget = make_budget(args.budget)
    reserve = budget.reserve
    timed(reserve, 50)
    print(f"{args.budget}, one thread: {percentiles(timed(reserve, args.count))}")
    results: list[float] = []
    lock = threading.Lock()

    def worker() -> None:
        samples = timed(reserve, args.count // args.threads)
        with lock:
            results.extend(samples)

    threads = [threading.Thread(target=worker) for _ in range(args.threads)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(f"{args.budget}, {args.threads} threads: {percentiles(results)}")
    samples = asyncio.run(timed_async(budget, args.count))
    print(f"{args.budget}, aacquire: {percentiles(samples)}")
    if args.budget == "shared":
        reset_cms_row(budget._engine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
