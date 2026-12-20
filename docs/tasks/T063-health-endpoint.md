---
id: T063
title: Health endpoint
status: Done
milestone: M7
related_prds: [P01]
related_decisions: [D02]
depends_on: [T051]
pr: "https://github.com/pierreofficial/mcp-giu/pull/136"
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

- [x] Healthy returns OK; a down database returns an error status (test). Evidence: `tests/integration/test_health.py::test_health_answers_ok_when_the_database_answers` serves the app against Postgres: `GET /healthz` returns 200 `{"status": "ok"}` with `Cache-Control: no-store`, and `HEAD` returns 200. `tests/unit/test_health_check.py::test_a_down_database_answers_503_and_reveals_nothing` points the check at a port with nothing listening: 503 `{"status": "unavailable"}`, the body names no host or port, and the log holds only the exception type. `test_a_database_that_does_not_answer_fails_within_the_timeout` uses a socket that never answers: the check fails within its timeout, and a second check doesn't start while the first is still waiting. `tests/unit/test_web.py::test_web_process_serves_mcp_and_the_authorization_server` runs `mcp-giu web` with no database: `/healthz` returns 503.
- [x] No CMS request is made by the health check (test). Evidence: every test in `tests/unit/test_health_check.py` serves the hosted app with the fake CMS and a credential source that counts calls, sends `GET /healthz` without a token (with the Host of a container address), and asserts that the fake CMS got no request and no credentials were read. The integration test asserts no CMS request too.

## Blockers

None.

## Open questions

None.
