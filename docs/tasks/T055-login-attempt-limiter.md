---
id: T055
title: Login attempt limiter
status: Ready
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T053]
pr: ""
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

- [ ] After 5 failed attempts for a username within 15 minutes, further attempts are blocked with no CMS request (test).
- [ ] After 20 attempts from one IP within an hour, further attempts are blocked, independently of the username limit (test).
- [ ] Delays after failures are 1, 2, 4, then 8 seconds (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What are the exact limits (failed attempts per username per hour, per IP) and the delay curve? The plan says "a few" ([P07](../prd/P07-student-login-and-onboarding.md#open-questions)). | Answered | 5 failed attempts per username per 15 minutes; 20 attempts per IP per hour; escalating delay of 1, 2, 4, then 8 seconds. (2026-12-19) |
