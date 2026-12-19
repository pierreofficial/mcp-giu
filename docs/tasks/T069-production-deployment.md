---
id: T069
title: Production deployment
status: Blocked
milestone: M8
related_prds: [P01]
related_decisions: [D02, D11]
depends_on: [T064, T065, T062, T068]
pr: ""
issue: 70
---

# T069: Production deployment

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: deployment](../engineering/operations.md#deployment), [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T064](T064-staging-deployment.md), [T065](T065-daily-backups.md), [T062](T062-metrics-and-alerts.md), [T068](T068-domain-and-https.md)

## What

Deploy production in Europe; production deploys by git tag.

## Why

Production deploys by tag (plan section 5).

## How

1. Add a tag-triggered deploy job.
2. Follow the [launch checklist](../engineering/operations.md#launch-checklist).

## Acceptance criteria

- [ ] Pushing a tag deploys production.
- [ ] The launch checklist is complete.

## Blockers

- The hosting provider is not chosen ([D11](../tdr/D11-hosting-region-and-provider.md)).

## Open questions

None.
