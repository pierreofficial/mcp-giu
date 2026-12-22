---
id: T116
title: Shared rate budget with live priority
status: In Review
milestone: M14
related_prds: [P13]
related_decisions: [D18, D15]
depends_on: [T113]
pr: "https://github.com/pierreofficial/mcp-giu/pull/294"
issue: 272
---

# T116: Shared rate budget with live priority

**Related:** [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits)  
**Depends on:** [T113](T113-notifications-data-model.md)

## What

`web` and the notifier take CMS and portal request slots from one Postgres-backed budget per upstream: 5 a second in total, at most 2.5 for background work, and only from capacity live requests leave ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 5).

## Why

The global caps are in-process today, so a second process would push the total past 5 a second ([P13](../prd/P13-telegram-notifications.md) R29).

## How

1. Design the limiter as decided in Q1 (D18 open point 1) and measure the latency it adds to a live request.
2. Replace the in-process global limiter in the CMS and portal clients with the shared one, keeping per-hop counting and the 2-second wait for live requests.
3. Background callers pass `priority=background`: they wait while live use in the last second is at or above half the cap, and never exceed `NOTIFY_CMS_RPS` and `NOTIFY_PORTAL_RPS` (default 2.5).
4. If Postgres can't be reached, `web` falls back to its current in-process cap and background callers get nothing.
5. Extend the [T102](T102-concurrency-load-test.md) load test with a background load and record the result in [operations](../engineering/operations.md#measured-results).

## Acceptance criteria

- [x] Under the load test, the total never exceeds 5 a second per upstream, and live requests always get at least 2.5 (test): `tests/unit/test_rate_budget.py` (`test_together_they_stay_within_the_cap_and_live_requests_come_first`, `test_live_requests_take_the_whole_cap_while_the_notifier_is_busy`), `tests/integration/test_shared_rate_budget.py` (`test_processes_share_one_cap`, `test_background_requests_wait_while_live_ones_use_half_the_cap`, `test_live_requests_still_get_the_rest_of_the_cap_after_background_ones`), and the [load test with `--background`](../engineering/operations.md#shared-rate-budget-t116): at most 5 slots in any second, at most 2 of them background, live waits and refusals as without the notifier.
- [x] With no live traffic, background requests stay at or under 2.5 a second (test): `tests/unit/test_rate_budget.py` (`test_background_keeps_to_its_own_cap`), `tests/integration/test_shared_rate_budget.py` (`test_background_requests_keep_to_their_own_cap`).
- [x] With the database down, live tool calls still work (test): `tests/unit/test_rate_limiter.py` (`test_live_tool_calls_still_reach_the_cms_while_the_database_is_down`), `tests/unit/test_rate_budget.py` (`test_live_requests_fall_back_to_the_process_cap_while_the_database_is_down`, `test_background_requests_get_nothing_while_the_database_is_down`), `tests/integration/test_shared_rate_budget.py` (`test_live_requests_fall_back_when_the_row_stays_locked`).
- [x] The added latency per live request is measured and recorded: about 4 ms at p50 and 6.5 ms at p99 on a local Postgres, 9 ms at p50 under the load test ([operations: measured results](../engineering/operations.md#shared-rate-budget-t116)). Production round trips are still to measure.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Limiter design: one row per upstream and second, or a token-bucket row updated with `SELECT ... FOR UPDATE` ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#open-points) open point 1) | Decided | A token-bucket row per upstream, locked with `SELECT ... FOR UPDATE` and timed by the Postgres clock; migration 0020 reshapes T113's `rate_budget` table ([data model](../engineering/data-model.md#rate_budget)). One transaction of two round trips per slot. |
