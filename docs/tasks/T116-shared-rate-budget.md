---
id: T116
title: Shared rate budget with live priority
status: Blocked
milestone: M14
related_prds: [P13]
related_decisions: [D18, D15]
depends_on: [T113]
pr: ""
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

- [ ] Under the load test, the total never exceeds 5 a second per upstream, and live requests always get at least 2.5 (test).
- [ ] With no live traffic, background requests stay at or under 2.5 a second (test).
- [ ] With the database down, live tool calls still work (test).
- [ ] The added latency per live request is measured and recorded.

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Limiter design: one row per upstream and second, or a token-bucket row updated with `SELECT ... FOR UPDATE` ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#open-points) open point 1) | Open |  |
