---
id: T057
title: Disconnect and data deletion
status: Ready
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T054, T055]
pr: ""
issue: 58
---

# T057: Disconnect and data deletion

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [design-system: disconnect pages](../engineering/design-system.md#disconnect-pages), [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T054](T054-nt-hash-vault.md), [T055](T055-login-attempt-limiter.md)

## What

Disconnect or logout deletes that connection's vault entry and revokes its tokens; add a "disconnect all devices" page; removing a student's last connection deletes all their personal data.

## Why

Students must be able to disconnect and delete their data ([P07](../prd/P07-student-login-and-onboarding.md) R11, R13, [P08](../prd/P08-privacy-and-trust.md)).

## How

1. Revocation deletes the vault entry and tokens for that connection only.
2. Add a "disconnect all devices" page (Q1): the student enters their username and password, checked with one CMS request through the login limiter ([T055](T055-login-attempt-limiter.md)); on success every connection of that student is revoked. It works without the AI client, for example after losing a phone. Follow [design-system](../engineering/design-system.md#disconnect-pages).
3. When a student's last connection is removed (disconnect, disconnect all, or 90 days unused), delete all their personal data: the `users` row, per-user cache, announcement history, file access records, search rows and sync state. Keep the shared file cache (Q2).

## Acceptance criteria

- [ ] Disconnecting one connection leaves others working (test).
- [ ] The disconnect-all page revokes every connection of the student after a correct username and password (test).
- [ ] A wrong password on that page revokes nothing and counts toward the login limits (test).
- [ ] After the last connection is removed, no row for that student remains in per-user tables, and shared `files` and `file_pages` rows are untouched (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How does a student who lost access to their AI client (for example a lost phone) disconnect or delete their data? The disconnect page design is also open ([P07](../prd/P07-student-login-and-onboarding.md#open-questions), [design-system](../engineering/design-system.md#disconnect-pages)). | Answered | Add a "disconnect all devices" page: the student re-enters username and password, which revokes all their connections. (2026-12-19) |
| Q2 | When a student's last connection is deleted or expires, is all their data (username, per-user cache, history) deleted? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered | Yes. Delete all personal data when the last connection is removed; keep the shared file cache. (2026-12-19) |
