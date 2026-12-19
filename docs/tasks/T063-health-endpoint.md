---
id: T063
title: Health endpoint
status: Ready
milestone: M7
related_prds: [P01]
related_decisions: [D02]
depends_on: [T051]
pr: ""
issue: 64
---

# T063: Health endpoint

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md)  
**Engineering:** [operations: monitoring](../engineering/operations.md#monitoring)  
**Depends on:** [T051](T051-streamable-http-server.md)

## What

Add a health endpoint that reports whether the web process and the database are up, without calling the CMS or revealing internals.

## Why

The plan lists a health endpoint for monitoring and deployment.

## How

1. Add the endpoint; check the database connection.
2. Return no version details or secrets.

## Acceptance criteria

- [ ] Healthy returns OK; a down database returns an error status (test).
- [ ] No CMS request is made by the health check (test).

## Blockers

None.

## Open questions

None.
