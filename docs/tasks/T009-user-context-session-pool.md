---
id: T009
title: UserContext and per-user session pool
status: In Progress
milestone: M1
related_prds: [P07]
related_decisions: [D04, D09]
depends_on: [T008]
pr: ""
issue: 10
---

# T009: UserContext and per-user session pool

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [architecture](../engineering/architecture.md), [security: isolation](../engineering/security.md#isolation)  
**Depends on:** [T008](T008-cms-ntlm-client.md)

## What

Add `UserContext` (who is calling, their CMS session) and a session pool that keeps one live CMS session per user, reuses it, and re-authenticates on expiry from a credential source.

## Why

Every tool runs as the calling student. A fresh login costs about 2.3 s, so sessions are reused. Dev mode and hosted mode share this core; only the credential source differs.

## How

1. Define `UserContext` with the user identifier and access to that user's CMS session.
2. Define a credential-source interface: dev mode reads env vars ([T011](T011-stdio-dev-mode.md)); hosted mode reads the vault ([T056](T056-hosted-user-context.md)).
3. Session pool: one session per user, reused; on expiry, log in again once from the credential source; on 401, raise and stop.
4. Tools receive `UserContext` and never take a user ID as an argument.

## Acceptance criteria

- [ ] Two calls for the same user reuse one session (test).
- [ ] An expired session re-authenticates once, then the call succeeds (fake CMS).
- [ ] A 401 during re-authentication is not retried (test).
- [ ] Two users never share a session (test).

## Blockers

None.

## Open questions

None.
