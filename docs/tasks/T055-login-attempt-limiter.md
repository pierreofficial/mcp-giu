---
id: T055
title: Login attempt limiter
status: Done
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T053]
pr: https://github.com/pierreofficial/mcp-giu/pull/129
issue: 56
---

# T055: Login attempt limiter

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: login page protection](../engineering/security.md#login-page-protection), [data-model: login_attempts](../engineering/data-model.md#login_attempts)  
**Depends on:** [T053](T053-login-page.md)

## What

Limit failed login attempts per username and attempts per source IP, with an increasing delay after each failure, and never more than one CMS request per attempt.

## Why

The public page must not be usable to lock another student's university account ([security](../engineering/security.md#login-page-protection)).

## How

1. Add the migration for `login_attempts` (keyed by `username_key`).
2. Before any CMS request, apply (Q1):
   - at most 5 failed attempts per username per 15 minutes;
   - at most 20 attempts per IP per hour;
   - an escalating delay of 1, 2, 4, then 8 seconds after failures.
3. Return `too_many_attempts` with the wait time.

## Acceptance criteria

- [x] After 5 failed attempts for a username within 15 minutes, further attempts are blocked with no CMS request (test). `tests/integration/test_login_limiter.py::test_five_failures_block_the_sixth_without_a_cms_request` signs in through the page with the fake CMS and the Postgres limiter: 5 wrong passwords make 5 CMS logins, and the 6th, even with the right password, gets HTTP 429, "Too many attempts. Try again in 15 minutes." and `Retry-After`, with no CMS request. `test_the_username_limit_ignores_the_ip_and_the_case` (5 failures from 5 IPs block a 6th IP), `test_a_success_resets_the_failures`, `test_an_unavailable_cms_is_not_a_failure`, `test_concurrent_attempts_cannot_pass_the_username_limit`; `tests/unit/test_login_page.py::test_a_failing_limiter_refuses_the_attempt` (no CMS request when the limiter fails).
- [x] After 20 attempts from one IP within an hour, further attempts are blocked, independently of the username limit (test). `test_twenty_attempts_per_ip_an_hour_whatever_the_username`: 20 successful sign-ins for 20 usernames block a 21st, new username from that IP until the first leaves the hour, while another IP goes ahead; `test_ipv6_clients_count_per_64_and_unknown_ips_share_one_limit`; `test_concurrent_attempts_cannot_pass_the_ip_limit` (fails without the advisory locks). The client IP behind proxies: `tests/unit/test_client_ip.py`, `tests/unit/test_login_page.py::test_the_client_ip_comes_from_a_trusted_proxy`.
- [x] Delays after failures are 1, 2, 4, then 8 seconds (test). `test_the_delays_after_failures_are_1_2_4_then_8_seconds` (fake clock): after the 1st to 4th failure the wait is 1, 2, 4, 8 s, still 0.5 s just before it ends and none after; the 5th failure blocks until the 1st is 15 minutes old. The wait is returned, not slept; the page shows it in seconds (`tests/unit/test_login_page.py::test_a_short_wait_is_shown_in_seconds`).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What are the exact limits (failed attempts per username per hour, per IP) and the delay curve? The plan says "a few" ([P07](../prd/P07-student-login-and-onboarding.md#open-questions)). | Answered | 5 failed attempts per username per 15 minutes; 20 attempts per IP per hour; escalating delay of 1, 2, 4, then 8 seconds. (2026-12-19) |
