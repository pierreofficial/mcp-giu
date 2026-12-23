---
id: T137
title: Stateless MCP over Streamable HTTP
status: In Progress
milestone: M8
related_prds: [P07]
related_decisions: [D02, D03, D15]
depends_on: [T051, T056]
pr: ""
issue: 345
---

# T137: Stateless MCP over Streamable HTTP

**Related:** [P07](../prd/P07-student-login-and-onboarding.md) R1 and R6, [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [dev-setup: hosted mode](../engineering/dev-setup.md#hosted-mode-web), [operations: caches and state across deploys](../engineering/operations.md#caches-and-state-across-deploys)  
**Depends on:** [T051](T051-streamable-http-server.md), [T056](T056-hosted-user-context.md)

## What

A chat keeps working after the hosted server restarts or after a long break. The server no longer keeps MCP sessions: every request to `/mcp` stands on its own, with its bearer token.

## Why

The MCP SDK kept each session in the memory of `web`. After a deploy, a restart or 30 minutes without a request, the old session ID got 404 "Session not found", and some AI apps then asked the student to connect again, although the sign-in itself (in Postgres) was still valid. The owner asked for the fix on 2026-12-23, as the first of three stacked tasks: T137, T138 (log refused `/mcp` requests), T143 (the per-user rate limit waits instead of refusing).

## How

1. `create_web_app` ([`web/app.py`](../../src/giu_cms_mcp/web/app.py)) passes `stateless_http=True` to the SDK's `streamable_http_app`. The SDK then builds a fresh transport for each POST, issues no `Mcp-Session-Id`, ignores one it is sent, and answers other methods with 405. The server's lifespan, and with it the CMS session pool, still lasts as long as the app.
2. The student already came from the bearer token of each request (T056), never from the session, so isolation, `last_seen_at` and disconnecting don't change. No tool uses what stateless mode removes: elicitation, sampling, progress or the client's name.
3. In stateless mode the SDK stops a tool call when its client disconnects before the reply; before, the call ran to its end. [`server.py`](../../src/giu_cms_mcp/server.py) logs it as `outcome: cancelled`, because the existing `crash` would count it as a bug.
4. `dev.py` and stdio don't use `create_web_app` and are unchanged.

## Acceptance criteria

- [x] `mcp-giu web` serves `/mcp` in stateless mode: no session ID is issued, and GET and DELETE answer 405 (tests): `tests/unit/test_web.py` (`test_a_tool_call_needs_no_session`, `test_only_post_is_served`).
- [x] A request with an old or unknown session ID, or without `initialize`, succeeds, also after a restart over the same database (tests): `test_a_tool_call_needs_no_session`, and `tests/integration/test_disconnect.py` (`test_a_chat_survives_a_restart_until_the_student_disconnects`, two app instances over one database).
- [x] Concurrent requests of two students, even with the same session ID, each see only their own data, and share one CMS session pool with one CMS login per student (test): `test_concurrent_students_with_one_session_id_stay_apart_and_log_in_once`.
- [x] A request without a valid token gets the same 401 and `WWW-Authenticate` header as before, with or without a session ID (the existing 401 test in `tests/unit/test_web.py`, now also run with an old session ID).
- [x] Revoking a connection takes effect on the next request (test): `test_a_chat_survives_a_restart_until_the_student_disconnects`.
- [x] A tool call whose client disconnected is logged as `cancelled`, not `crash`, and a refused password is still never sent again (test): `test_a_password_refused_after_the_client_left_is_never_sent_again`.
- [x] Tool calls are not slower at realistic load: see [Measurements](#measurements).
- [x] No migration and no change to tokens, so no student signs in again.

## Measurements

One development machine, in one container, 2026-12-23. "Before" is `main` at `8e3f362`. Milliseconds unless stated.

The cost of the transport alone: a tool that does nothing, called with raw POSTs of the 2025-06-18 protocol. Medians over alternating runs (5 runs, and 3 for the paced rows).

| | p50 before | p50 after | p95 before | p95 after |
|---|---:|---:|---:|---:|
| One call at a time | 3.3 | 3.5 | 4.6 | 5.1 |
| New chat (`initialize` and first call) | 9.4 | 8.0 | 11.8 | 10.8 |
| 20 calls/s | 4.5 | 4.8 | 6.2 | 6.0 |
| 100 calls/s | 3.9 | 3.7 | 6.2 | 5.5 |
| 20 clients without a pause (the server is saturated) | 51 | 56 | 84 | 166 |

- A call costs about 0.2 ms more, against 40 ms for the fastest real tool call (a cached read).
- Only a saturated server is measurably slower: about 300 calls/s instead of 340, with a longer p95.

The whole path: the load test of `tests/benchmark/load.py` (20 students, seed 102), with its client set to the handshake protocol (`mode="legacy"`), because by default it uses protocol 2026-07-28, which this change doesn't affect. Seconds.

| | p50 before | p50 after | p95 before | p95 after |
|---|---:|---:|---:|---:|
| Cached read calls | 0.05 | 0.05 | 0.16 | 0.11 |
| First-time read calls | 0.08 | 0.09 | 14.45 | 11.55 |
| Other calls | 0.79 | 0.83 | 2.38 | 2.44 |

One run each, so small differences are noise; the p95 of first-time reads is time in the OCR queue. Both runs made 150 CMS requests with 20 logins, with no failed job or error, and `web` used 5.1% and 5.5% of one core.

## Notes

- **What AI apps see:** no `Mcp-Session-Id` in the reply to `initialize`; GET and DELETE on `/mcp` answer 405, which the MCP specification allows.
- An app that gives up on a slow call and tries again now starts the call again, instead of finding the result of the first one. Work in the job queue goes on either way.
- Clients on protocol 2026-07-28 or later were already served without sessions by the SDK and see no change.
- **Rollback:** revert the PR and deploy. There is no data to undo and no student signs in again, but a chat opened while stateless has no session ID, so its app may have to reconnect once, as after a restart before this task.

## Blockers

None.

## Open questions

None.
