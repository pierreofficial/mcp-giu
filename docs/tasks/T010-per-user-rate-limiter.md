---
id: T010
title: Per-user rate limiter toward the CMS
status: In Review
milestone: M1
related_prds: [P01]
related_decisions: [D08]
depends_on: [T008]
pr: "https://github.com/pierreofficial/mcp-giu/pull/95"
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
2. Allow each user 30 CMS requests per minute with a burst of 10 (Q1). A token bucket of 10 that refills at 30 per minute sets the burst; a sliding 60-second window of 30 requests keeps any minute at 30, which the bucket alone would exceed (10 + 30 in the first minute). The limiter is checked in `SessionPool.get`, the single per-user request path ([T009](T009-user-context-session-pool.md)); one call counts as one request, including its NTLM handshake legs and redirect hops.
3. Return the `rate_limited` error when exceeded ([design-system](../engineering/design-system.md#errors)).

## Acceptance criteria

- [x] Requests above the limit are not sent and return `rate_limited` (test). Evidence: `test_requests_above_the_limit_are_not_sent_and_return_rate_limited` in `tests/unit/test_rate_limiter.py` passes: after 10 `UserContext.cms_get` calls, the next three raise `RateLimitedError` with `code == "rate_limited"` and the fake CMS records no new request. A refused request uses nothing up: one token later (2 s on the fake clock), exactly one more request is sent.
- [x] With a fake clock, a user can send at most 10 requests at once and at most 30 in a minute (test). Evidence: `test_at_most_10_at_once_and_30_in_a_minute` passes: at one instant 10 requests pass and the 11th is refused; sending as fast as allowed for five minutes in 0.1 s steps, no instant has more than 10, no 60-second window has more than 30, and each minute gets exactly 30; after a long pause the burst is 10 again.
- [x] One user hitting the limit doesn't affect another user (test). Evidence: `test_one_user_at_the_limit_does_not_affect_another` passes: user A is refused after 10 requests through `SessionPool.get`, then user B still sends its own 10 (each 200, on a second fake CMS) before being refused.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What per-user rate limit (requests per second or minute, burst size) should apply? The plan sets no values ([D08](../tdr/D08-read-only-request-allow-list.md#open-points)). | Answered | 30 CMS requests per minute per user, with a burst of 10. (2026-12-19) |
