---
id: T058
title: 90-day vault expiry
status: Ready
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T054]
pr: ""
issue: 59
---

# T058: 90-day vault expiry

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T054](T054-nt-hash-vault.md)

## What

A scheduled cleanup deletes vault entries (and their tokens) unused for 90 days.

## Why

The plan sets a 90-day expiry matching the refresh-token lifetime ([P07](../prd/P07-student-login-and-onboarding.md) R12).

## How

1. Run the cleanup periodically in the worker (it touches only database rows, no credentials are decrypted).
2. Delete by `last_used_at` older than 90 days.

## Acceptance criteria

- [ ] An entry unused for 90 days is deleted; a recent one isn't (fake clock test).

## Blockers

None.

## Open questions

None.
