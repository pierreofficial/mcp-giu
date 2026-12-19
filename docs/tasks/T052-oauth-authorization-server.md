---
id: T052
title: OAuth 2.1 authorization server
status: Ready
milestone: M6
related_prds: [P07]
related_decisions: [D02, D03, D04]
depends_on: [T051, T004]
pr: ""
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

- [ ] A client registers dynamically and completes the PKCE flow (test).
- [ ] Access tokens expire after 1 hour, and the refresh token issues a new one (fake clock).
- [ ] Refresh tokens expire after 90 days (fake clock).
- [ ] Revocation invalidates the tokens (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the access-token lifetime? Only the 90-day refresh-token lifetime is set ([P07](../prd/P07-student-login-and-onboarding.md#open-questions), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)). | Answered | 1 hour, renewed with the refresh token (90 days). (2026-12-19) |
