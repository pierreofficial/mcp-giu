---
id: T055
title: Login attempt limiter
status: Blocked
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T053]
pr: ""
---

# T055: Login attempt limiter

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: login page protection](../engineering/security.md#login-page-protection), [data-model: login_attempts](../engineering/data-model.md#login_attempts)  
**Depends on:** [T053](T053-login-page.md)

## What

Limit failed login attempts per username per hour and per source IP, with an increasing delay after each failure, and never more than one CMS request per attempt.

## Why

The public page must not be usable to lock another student's university account ([security](../engineering/security.md#login-page-protection)).

## How

1. Add the migration for `login_attempts` (keyed by `username_key`).
2. Apply the limits and delay curve decided in Q1 before any CMS request.
3. Return `too_many_attempts` with the wait time.

## Acceptance criteria

- [ ] The limit per username blocks further CMS requests (test).
- [ ] The limit per IP works independently (test).
- [ ] Delays increase as decided (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What are the exact limits (failed attempts per username per hour, per IP) and the delay curve? The plan says "a few" ([P07](../prd/P07-student-login-and-onboarding.md#open-questions)). | Open | |
