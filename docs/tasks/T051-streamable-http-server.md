---
id: T051
title: Streamable HTTP transport
status: Ready
milestone: M6
related_prds: [P07]
related_decisions: [D02, D03]
depends_on: [T011]
pr: ""
issue: 52
---

# T051: Streamable HTTP transport

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [architecture: component overview](../engineering/architecture.md#component-overview)  
**Depends on:** [T011](T011-stdio-dev-mode.md)

## What

Serve the MCP server over Streamable HTTP at `/mcp`, with the same tools and core as dev mode.

## Why

The hosted remote MCP is the production target ([D02](../tdr/D02-hosted-remote-mcp-as-production.md)).

## How

1. Add the hosted entry point with the `mcp` SDK's Streamable HTTP transport.
2. Requests without a valid token are rejected; OAuth is added in [T052](T052-oauth-authorization-server.md).
3. Dev mode keeps working unchanged.

## Acceptance criteria

- [ ] MCP Inspector connects over HTTP and lists the tools.
- [ ] Dev mode still works.
- [ ] Unauthenticated calls are rejected.

## Blockers

None.

## Open questions

None.
