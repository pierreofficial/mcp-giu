---
id: T062
title: Metrics, error tracking and alerts
status: Blocked
milestone: M7
related_prds: [P01]
related_decisions: [D11]
depends_on: [T061]
pr: ""
issue: 63
---

# T062: Metrics, error tracking and alerts

**Related:** [P01](../prd/P01-product-overview.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: monitoring](../engineering/operations.md#monitoring), [operations: parser breakage](../engineering/operations.md#parser-breakage)  
**Depends on:** [T061](T061-structured-logging.md)

## What

Add request metrics, error tracking, and alerts when CMS errors or 401s spike and when a parser reports `layout_changed`.

## Why

Parser breakage and CMS problems must be noticed, not silent ([operations](../engineering/operations.md#monitoring)).

## How

1. Use the tools decided in Q1.
2. Send alerts to the destination decided in Q2.
3. Metrics and error reports must follow the logging rules (no secrets, no CMS content).

## Acceptance criteria

- [ ] A forced `layout_changed` fires an alert.
- [ ] A burst of 401s fires an alert.
- [ ] No secret appears in metrics or error reports (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which metrics and error-tracking tools are used? | Open | |
| Q2 | Where do alerts go (email, chat, phone)? | Open | |
