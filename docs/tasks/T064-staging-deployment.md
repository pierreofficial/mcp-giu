---
id: T064
title: Staging deployment
status: Blocked
milestone: M7
related_prds: [P01]
related_decisions: [D02, D11]
depends_on: [T051, T052, T053, T054, T056, T059, T060, T061, T063]
pr: ""
issue: 65
---

# T064: Staging deployment

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: deployment](../engineering/operations.md#deployment), [operations: environments](../engineering/operations.md#environments)  
**Depends on:** [T051](T051-streamable-http-server.md), [T052](T052-oauth-authorization-server.md), [T053](T053-login-page.md), [T054](T054-nt-hash-vault.md), [T056](T056-hosted-user-context.md), [T059](T059-global-cms-cap.md), [T060](T060-kill-switch.md), [T061](T061-structured-logging.md), [T063](T063-health-endpoint.md)

## What

Deploy staging (same image, test accounts) in Europe; GitHub Actions deploys it on each merge to `main`.

## Why

M7 is done when staging runs the full flow from Claude web.

## How

1. Provision `web`, `worker`, Postgres and the volume at the chosen provider.
2. Add the deploy step to CI on merge.
3. Manage secrets with the provider's secret store, never in the repo.
4. Run the full flow from Claude web with the test accounts decided in Q1.

## Acceptance criteria

- [ ] A merge to `main` deploys to staging.
- [ ] Claude web adds the connector, logs in and calls tools on staging (M7 milestone check).

## Blockers

- The hosting provider is not chosen ([D11](../tdr/D11-hosting-region-and-provider.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which CMS accounts are the staging "test accounts"? The plan names test accounts but not whose. | Open | |
