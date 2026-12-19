---
id: T065
title: Daily Postgres backups
status: Blocked
milestone: M7
related_prds: [P08]
related_decisions: [D11, D04]
depends_on: [T064]
pr: ""
issue: 66
---

# T065: Daily Postgres backups

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [operations: backups](../engineering/operations.md#backups)  
**Depends on:** [T064](T064-staging-deployment.md)

## What

Daily Postgres backups in the hosting region, with a tested restore.

## Why

The plan requires daily backups; vault entries in backups stay useless without the students' tokens ([operations](../engineering/operations.md#backups)).

## How

1. Use the backup mechanism of the chosen provider, or a scheduled dump, in Europe.
2. Restore once into a scratch database and run the app's migrations check.

## Acceptance criteria

- [ ] A backup is produced daily.
- [ ] A restore was tested and documented in operations.

## Blockers

- The hosting provider is not chosen ([D11](../tdr/D11-hosting-region-and-provider.md)).

## Open questions

None.
