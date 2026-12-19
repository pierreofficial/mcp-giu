---
id: T011
title: stdio dev mode
status: In Review
milestone: M1
related_prds: [P07]
related_decisions: [D03]
depends_on: [T006, T009]
pr: "https://github.com/pierreofficial/mcp-giu/pull/100"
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

- [x] MCP Inspector connects over stdio and lists the tools. Evidence: with MCP Inspector 2.19.0, `npx @modelcontextprotocol/inspector --cli uv run --env-file <.env> mcp-giu stdio --method tools/list` (and the Claude Desktop form, `uv run --directory <repo> --env-file <.env> mcp-giu stdio`, from another folder) connected and returned `{"tools": []}`: no tools are registered until [T012](T012-list-courses-current.md). `tests/unit/test_dev_mode_stdio.py::test_stdio_handshake_lists_tools_and_opens_no_network_socket` runs `python -m giu_cms_mcp stdio` as a subprocess with the SDK's stdio client: the handshake succeeds, the server is `giu-cms` and `tools/list` answers. `test_every_call_gets_its_own_user_context` (in-process, with a test-only tool) shows each call gets its own `UserContext` for the dev user from the env-var credential source, logged in to the fake CMS. A manual run with the real account made one login through the same path (`EnvCredentialSource` → `SessionPool` → `UserContext.cms_get`) and got the CMS home page (200).
- [x] Dev mode opens no network port. Evidence: the server only uses stdin and stdout (`MCPServer.run("stdio")`). On Linux (CI, and the Docker job with `--network none`) the stdio test maps the server process's socket file descriptors to `/proc/net/{tcp,tcp6,udp,udp6}` while it is connected and finds no TCP or UDP socket at all; `test_socket_check_sees_a_listening_socket` shows the check catches a listening socket. On Windows, `Get-NetTCPConnection` and `Get-NetUDPEndpoint` for the running server show no listening socket and no UDP endpoint, only the asyncio event loop's internal loopback socket pair (connected to itself).
- [x] Credentials are never printed at startup or on error. Evidence: the stdio test checks that the server's stderr (its startup line) contains neither the username nor the password; stdout carries only MCP messages. `test_entrypoint_stdio_names_missing_variables_without_values` checks a missing variable is named without printing the username (exit code 1). `test_rejected_account_is_reported_once_and_never_retried` checks that on a 401 the error is logged once, naming `GIU_USERNAME` and `GIU_PASSWORD` but not their values, and that no further request is sent; `EnvCredentialSource` keeps only the NT hash (in a `Secret`) and its `repr` shows nothing. The live run logged nothing containing the credentials.

## Blockers

None.

## Open questions

None.
