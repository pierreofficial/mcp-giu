---
id: T056
title: Hosted UserContext and re-authentication
status: Blocked
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T054, T009]
pr: ""
---

# T056: Hosted UserContext and re-authentication

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [architecture: tool call flow](../engineering/architecture.md#tool-call-flow), [security: lockout protection](../engineering/security.md#lockout-protection)  
**Depends on:** [T054](T054-nt-hash-vault.md), [T009](T009-user-context-session-pool.md)

## What

In hosted mode, build `UserContext` from the access token and vault entry, re-authenticate expired CMS sessions from the vault, and on the first 401 mark the entry invalid and return `auth_invalid`.

## Why

Students should never notice session expiry, and a changed password must not lock their account ([P07](../prd/P07-student-login-and-onboarding.md) R6, R9).

## How

1. Implement the vault credential source for the session pool ([T009](T009-user-context-session-pool.md)).
2. Apply the answers to Q1 and Q2 for several connections of one student.
3. Update `last_used_at` for the 90-day expiry.

## Acceptance criteria

- [ ] Two test accounts work side by side and can't see each other's data (M6 milestone check).
- [ ] Session expiry re-authenticates silently (fake CMS).
- [ ] The first 401 marks the entry invalid and nothing is retried (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | With several connections, should the first 401 for a username invalidate all of that username's entries, so only one bad attempt reaches the CMS? ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)) | Open | |
| Q2 | Is the one live CMS session shared across a student's connections, and which connection's entry re-authenticates it? ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)) | Open | |
