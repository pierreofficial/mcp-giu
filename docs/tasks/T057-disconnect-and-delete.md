---
id: T057
title: Disconnect and data deletion
status: Blocked
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T054]
pr: ""
---

# T057: Disconnect and data deletion

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [design-system: disconnect page](../engineering/design-system.md#disconnect-page), [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T054](T054-nt-hash-vault.md)

## What

Disconnect or logout deletes that connection's vault entry and revokes its tokens; add the way a student deletes all their data.

## Why

Students must be able to disconnect and delete their data ([P07](../prd/P07-student-login-and-onboarding.md) R11, R13, [P08](../prd/P08-privacy-and-trust.md)).

## How

1. Revocation deletes the vault entry and tokens for that connection only.
2. Implement full deletion and the case of a lost AI client as decided in Q1.
3. Apply the retention rule decided in Q2.

## Acceptance criteria

- [ ] Disconnecting one connection leaves others working (test).
- [ ] After deletion, no row for that student remains in per-user tables (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How does a student who lost access to their AI client (for example a lost phone) disconnect or delete their data? The disconnect page design is also open ([P07](../prd/P07-student-login-and-onboarding.md#open-questions), [design-system](../engineering/design-system.md#disconnect-page)). | Open | |
| Q2 | When a student's last connection is deleted or expires, is all their data (username, per-user cache, history) deleted? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Open | |
