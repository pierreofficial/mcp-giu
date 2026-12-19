---
id: T072
title: Client compatibility check
status: Ready
milestone: M8
related_prds: [P01]
related_decisions: [D02]
depends_on: [T069]
pr: ""
issue: 73
---

# T072: Client compatibility check

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md)  
**Engineering:** [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T069](T069-production-deployment.md)

## What

Check the full flow from the Claude mobile app, and check whether VS Code and Cursor work.

## Why

M8 is done when it works end-to-end from the Claude mobile app; VS Code and Cursor are to be checked ([D02](../tdr/D02-hosted-remote-mcp-as-production.md#open-points)).

## How

1. Add the connector, log in and call each tool from Claude mobile.
2. Repeat in VS Code and Cursor; record results in P01 and D02.

## Acceptance criteria

- [ ] Claude mobile works end-to-end (M8 milestone check).
- [ ] VS Code and Cursor results are recorded.

## Blockers

None.

## Open questions

None.
