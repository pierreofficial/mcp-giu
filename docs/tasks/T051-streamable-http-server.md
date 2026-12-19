---
id: T051
title: Streamable HTTP transport
status: In Review
milestone: M6
related_prds: [P07]
related_decisions: [D02, D03]
depends_on: [T011]
pr: "https://github.com/pierreofficial/mcp-giu/pull/107"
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

- [x] MCP Inspector connects over HTTP and lists the tools. Evidence: no tokens are issued before [T052](T052-oauth-authorization-server.md), so the check used the hosted server from `create_hosted_server` and `create_web_app` with a test token verifier, served by uvicorn on `127.0.0.1:8765`. With MCP Inspector 2.19.0, `npx @modelcontextprotocol/inspector --cli http://localhost:8765/mcp --transport http --header "Authorization: Bearer <test token>" --method tools/list` connected and returned `list_courses`; the same command without the header was refused (the Inspector asked for OAuth). `tests/unit/test_web.py::test_lists_the_tools_over_http_with_a_valid_token` does the same with the SDK's Streamable HTTP client and a bearer token, and sends no CMS request. `test_tool_calls_run_as_the_token_subject` (with a test-only tool) shows each call's `UserContext` is for the token's subject. `test_web_process_serves_mcp_and_rejects_every_token` starts `python -m giu_cms_mcp web` as a subprocess and gets an answer from `/mcp` on the configured port.
- [x] Dev mode still works. Evidence: `create_server` only gained optional `auth` and `token_verifier` arguments, which dev mode doesn't pass; `mcp-giu stdio` is unchanged. The dev-mode tests (`test_dev_mode.py`, `test_dev_mode_stdio.py`, including the stdio subprocess handshake and the no-network-socket check) pass unchanged, and MCP Inspector 2.19.0 over stdio (`--cli ... python -m giu_cms_mcp stdio --method tools/list`) still lists `list_courses`.
- [x] Unauthenticated calls are rejected. Evidence: `test_rejects_requests_without_a_valid_token` checks that a request with no `Authorization` header, an unknown bearer token, Basic credentials or a token without the `Bearer` scheme gets HTTP 401 with `WWW-Authenticate: Bearer ... resource_metadata="<PUBLIC_URL>/.well-known/oauth-protected-resource/mcp"`, and that the metadata names the resource. `test_rejects_a_token_issued_for_another_server` checks a token for another resource gets 401 (RFC 8707), and `test_rejects_a_host_other_than_the_public_one` that a request for another `Host` gets 421. In production `mcp-giu web` uses `NoTokensYet`, which accepts no token (`test_production_verifier_accepts_no_token`); the subprocess test checks a real `mcp-giu web` process answers 401 to a bearer token.

## Blockers

None.

## Open questions

None.
