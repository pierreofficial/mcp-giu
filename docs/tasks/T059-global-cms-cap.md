---
id: T059
title: Global CMS request cap
status: Ready
milestone: M7
related_prds: [P01]
related_decisions: [D08, D15]
depends_on: [T010]
pr: ""
issue: 60
---

# T059: Global CMS request cap

**Related:** [P01](../prd/P01-product-overview.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits)  
**Depends on:** [T010](T010-per-user-rate-limiter.md)

## What

Cap requests toward the CMS at **5 per second for the whole server**, across all users, on top of the per-user limit from [T010](T010-per-user-rate-limiter.md).

## Why

One server serves many students. The per-user limit alone lets many students together overload the CMS, and all of them come from one IP (plan section 4c, [operations: known risks](../engineering/operations.md#known-risks)).

## How

1. Add a global limiter in `cms/` (for example `GlobalRateLimiter` next to `RateLimiter` in `cms/rate_limiter.py`): a thread-safe token bucket that refills at the configured rate, with a burst equal to one second's worth (5).
2. Read the rate from a new web setting `GIU_CMS_GLOBAL_RPS` (default `5`; a positive number; an invalid value raises `ConfigError` naming the variable). Only `web` reads it; the worker never talks to the CMS and refuses `GIU_*` variables ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
3. Check it in `SessionPool` after the per-user limiter, so a request refused by the per-user limit doesn't use a global token. Count requests the same way as T010: one `SessionPool.get` is one request, including NTLM legs and redirects.
4. When no token is free, wait up to 2 seconds for one. If none comes, raise `RateLimitedError` (`rate_limited`) without sending the request. A short wait smooths normal bursts; a longer queue would only hold tool calls open.
5. Document the setting in [dev-setup](../engineering/dev-setup.md#environment-variables) and update [operations: rate limits](../engineering/operations.md#rate-limits) with the value.
6. Tests with a fake clock: 5 requests in one second pass; the 6th waits and passes once a token refills; requests still over the cap after the wait raise `rate_limited`; requests from different users share the cap; the per-user limit still applies; the setting changes the rate.

The cap is global only while `web` runs one replica, which [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing) requires (max 1 replica). Scaling out later needs a shared limiter.

## Acceptance criteria

- [ ] With the default setting, at most 5 CMS requests leave the server in any one-second window across all users (test).
- [ ] A request over the cap waits up to 2 seconds, then returns `rate_limited` without being sent (test).
- [ ] The cap is set by `GIU_CMS_GLOBAL_RPS`, without a code change; an invalid value fails at start with a clear error (test).
- [ ] dev-setup and operations name the setting and the 5 req/s value.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the global cap on requests per second toward the CMS? ([D08](../tdr/D08-read-only-request-allow-list.md#open-points)) | Answered | 5 requests per second for the whole server, as a setting so it can be tuned after the beta. (owner, 2026-12-20) |