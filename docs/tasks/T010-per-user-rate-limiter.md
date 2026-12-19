---
id: T010
title: Per-user rate limiter toward the CMS
status: In Progress
milestone: M1
related_prds: [P01]
related_decisions: [D08]
depends_on: [T008]
pr: ""
issue: 11
---

# T010: Per-user rate limiter toward the CMS

**Related:** [P01](../prd/P01-product-overview.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits), [cms-reference: politeness](../engineering/cms-reference.md#politeness)  
**Depends on:** [T008](T008-cms-ntlm-client.md)

## What

Limit how many CMS requests one user can make per unit of time. When the limit is hit, the tool returns `rate_limited`.

## Why

The plan requires a per-user rate limit toward the CMS to stay polite and avoid getting the server blocked.

## How

1. Add a limiter in the `cms` module keyed by user, applied before each request.
2. Allow each user 30 CMS requests per minute with a burst of 10 (Q1).
3. Return the `rate_limited` error when exceeded ([design-system](../engineering/design-system.md#errors)).

## Acceptance criteria

- [ ] Requests above the limit are not sent and return `rate_limited` (test).
- [ ] With a fake clock, a user can send at most 10 requests at once and at most 30 in a minute (test).
- [ ] One user hitting the limit doesn't affect another user (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What per-user rate limit (requests per second or minute, burst size) should apply? The plan sets no values ([D08](../tdr/D08-read-only-request-allow-list.md#open-points)). | Answered | 30 CMS requests per minute per user, with a burst of 10. (2026-12-19) |
