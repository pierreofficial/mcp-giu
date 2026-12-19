---
id: T059
title: Global CMS request cap
status: Blocked
milestone: M7
related_prds: [P01]
related_decisions: [D08]
depends_on: [T010]
pr: ""
issue: 60
---

# T059: Global CMS request cap

**Related:** [P01](../prd/P01-product-overview.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits)  
**Depends on:** [T010](T010-per-user-rate-limiter.md)

## What

Add a global cap on requests per second toward the CMS across all users.

## Why

One server serves many students; the CMS must not be overloaded (plan section 4c, known risks).

## How

1. Add a shared limiter before the per-user limiter.
2. Use the value decided in Q1; make it a setting so it can be tuned.
3. Return `rate_limited` when the cap is hit.

## Acceptance criteria

- [ ] Requests above the cap wait or return `rate_limited` (test).
- [ ] The cap is configurable without a code change.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the global cap on requests per second toward the CMS? ([D08](../tdr/D08-read-only-request-allow-list.md#open-points)) | Open | |
