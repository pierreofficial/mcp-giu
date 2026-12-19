---
id: T011
title: stdio dev mode
status: In Progress
milestone: M1
related_prds: [P07]
related_decisions: [D03]
depends_on: [T006, T009]
pr: ""
issue: 12
---

# T011: stdio dev mode

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [dev-setup](../engineering/dev-setup.md)  
**Depends on:** [T006](T006-config-and-secret-types.md), [T009](T009-user-context-session-pool.md)

## What

Run the FastMCP server over stdio with one account read from environment variables. OAuth is skipped.

## Why

Dev mode is how the developer builds and tests with MCP Inspector or Claude Desktop ([P07](../prd/P07-student-login-and-onboarding.md) R14). It must use the same core code as hosted mode.

## How

1. Create the FastMCP server and an entry point that starts it on stdio.
2. Build a `UserContext` from the env-var credential source for every call.
3. Never listen on a network port in dev mode.
4. Document how to connect MCP Inspector and Claude Desktop in [dev-setup](../engineering/dev-setup.md).

## Acceptance criteria

- [ ] MCP Inspector connects over stdio and lists the tools.
- [ ] Dev mode opens no network port.
- [ ] Credentials are never printed at startup or on error.

## Blockers

None.

## Open questions

None.
