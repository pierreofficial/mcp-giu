---
id: T052
title: OAuth 2.1 authorization server
status: In Review
milestone: M6
related_prds: [P07]
related_decisions: [D02, D03, D04]
depends_on: [T051, T004]
pr: "https://github.com/pierreofficial/mcp-giu/pull/115"
issue: 53
---

# T052: OAuth 2.1 authorization server

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [data-model: identity and vault](../engineering/data-model.md#identity-and-vault), [architecture: login flow](../engineering/architecture.md#login-flow)  
**Depends on:** [T051](T051-streamable-http-server.md), [T004](T004-database-access-and-migrations.md)

## What

Add OAuth 2.1: authorization code with PKCE, dynamic client registration, token and revocation endpoints, access tokens and 90-day refresh tokens.

## Why

Claude web, mobile and desktop add custom connectors through OAuth ([P07](../prd/P07-student-login-and-onboarding.md)).

## How

1. Use the `mcp` SDK's OAuth provider support ([D03](../tdr/D03-python-fastmcp-streamable-http.md)).
2. Add migrations for `oauth_clients` and `oauth_tokens`.
3. Refresh tokens last 90 days; access tokens last 1 hour and are renewed with the refresh token (Q1).
4. The per-connection vault key is carried in the tokens ([T054](T054-nt-hash-vault.md)) without being stored.

## Acceptance criteria

- [x] A client registers dynamically and completes the PKCE flow (test). `tests/integration/test_oauth.py::test_an_mcp_client_connects_refreshes_and_disconnects_over_http` serves the hosted app with uvicorn and, over HTTP, registers at `/register`, is sent from `/authorize` (PKCE S256) to `/login?request=…`, signs in through `GiuOAuthProvider.complete_authorization` (the hook the login page of [T053](T053-login-page.md) calls), exchanges the code with its verifier at `/token`, and calls a tool over `/mcp` as the signed-in user. Migration `0004` creates `oauth_clients` and `oauth_tokens` (`test_migration_creates_the_tables`, `test_downgrade_removes_the_tables_and_upgrade_restores_them`). A code works once and reusing it revokes the connection (`test_a_code_works_once_and_reusing_it_revokes_the_connection`).
- [x] Access tokens expire after 1 hour, and the refresh token issues a new one (fake clock). `test_access_token_lasts_an_hour_and_carries_the_connection` (valid at 59:59, rejected at 1:00:00) and `test_refresh_issues_a_new_hour_and_another_90_days`; over HTTP the refreshed token works and the previous access token gets 401.
- [x] Refresh tokens expire after 90 days (fake clock). `test_refresh_issues_a_new_hour_and_another_90_days`: a refresh token still works 1 second before 90 days, and the one it issued is rejected 90 days later. Reusing a rotated refresh token revokes the connection (`test_reusing_a_rotated_refresh_token_revokes_the_connection`).
- [x] Revocation invalidates the tokens (test). Over HTTP, `/revoke` with the refresh token makes the access token get 401 and the refresh token `invalid_grant`, and calls the `on_connection_revoked` hook; `test_revoking_a_token_revokes_the_connection_only` checks other connections keep working. The HTTP test also checks that neither the database nor the logs hold a code, token or connection key, and that the logs hold no client secret.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the access-token lifetime? Only the 90-day refresh-token lifetime is set ([P07](../prd/P07-student-login-and-onboarding.md#open-questions), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)). | Answered | 1 hour, renewed with the refresh token (90 days). (2026-12-19) |
