---
id: T138
title: Log refused /mcp requests
status: In Review
milestone: M8
related_prds: [P07]
related_decisions: [D02, D15]
depends_on: [T061, T137]
pr: 349
issue: 348
---

# T138: Log refused /mcp requests

**Related:** [P07](../prd/P07-student-login-and-onboarding.md) R1, [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: metrics from logs](../engineering/operations.md#metrics-from-logs), [security: logging rules](../engineering/security.md#logging-rules)  
**Depends on:** [T061](T061-structured-logging.md), [T137](T137-stateless-mcp.md)

## What

When `/mcp` refuses a request, the server writes one log event with the HTTP method, the status and the duration. It says nothing about who sent the request.

## Why

There is no access log on purpose, and a `tool_call` event only exists once a tool starts. A request refused before that (401, 404, 405, 421, ...) left no trace, so an AI app that fails to connect for a student couldn't be seen in production. The owner approved it on 2026-12-23 as the second of three stacked tasks: T137, T138, T143.

## How

1. `McpRefusalLog` ([`web/refusal_log.py`](../../src/giu_cms_mcp/web/refusal_log.py)) is a small ASGI middleware like `StrictTransportSecurity`. It reads the status when the response starts, so it doesn't buffer or change the response. `create_web_app` adds it last, which puts it outside every other middleware that can refuse a request.
2. The event is `mcp_request_refused` at level info, with `method`, `status` and `duration_ms` (the time until the response starts).
3. The method comes from the caller, so only the standard ones are logged as they are; anything else is `other`.
4. If the app raises before a response starts, Starlette answers 500 outside this middleware, so the event is logged with status 500 and the error goes on as before.
5. If the client leaves before the reply, the SDK sends a 400 that nobody receives. That isn't a refusal and is not logged; the tool call already says `outcome: cancelled` (T137).
6. Only the exact path `/mcp` is covered. `/mcp/` answers with a redirect, which is not an error.

## Acceptance criteria

- [x] Every `/mcp` response with status 400 or more writes one `mcp_request_refused` event through the JSON logger (test through the real app: no token, wrong token, GET, DELETE, wrong `Host`, unsupported `Accept`, an error while checking the token): `tests/unit/test_refusal_log.py` (`test_a_refused_request_is_one_event_without_the_caller`).
- [x] Its only fields are the method, the status and the duration; the token, IP, user agent, session ID and query string of the request are not in the line (same test).
- [x] A method the caller made up is logged as `other` (same test).
- [x] Successful requests and other paths are not logged (test): `test_successful_requests_and_other_paths_are_not_logged`.
- [x] A client that leaves before the reply, or an error after a successful response started, is not logged as a refusal (tests): `test_a_client_that_leaves_before_the_reply_is_not_a_refusal`, `test_an_error_after_a_successful_start_is_not_a_refusal`.
- [x] [operations](../engineering/operations.md#metrics-from-logs) lists the event and says which refusals are normal.
- [x] No alert rule and no infrastructure change.

## Notes

- **What the event can't tell:** which student or app was refused, or why. A 401 for a first connection looks the same as one for an expired token.
- For a wrong `Host` or `Origin` the MCP SDK already writes its own warning, which quotes that header. This task doesn't change it.
- **Example:** `{"ts": "2026-12-23T19:36:40.627+00:00", "level": "info", "process": "web", "logger": "giu_cms_mcp.web.refusal_log", "event": "mcp_request_refused", "method": "POST", "status": 401, "duration_ms": 0}`
- **Rollback:** revert the PR and deploy. There is no data or setting to undo.

## Blockers

None.

## Open questions

None.
