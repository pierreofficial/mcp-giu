---
id: T009
title: UserContext and per-user session pool
status: In Review
milestone: M1
related_prds: [P07]
related_decisions: [D04, D09]
depends_on: [T008]
pr: "https://github.com/pierreofficial/mcp-giu/pull/94"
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
3. Session pool: one session per user, reused; on expiry, log in again once from the credential source; on 401, raise and stop. The CMS answers an expired session with an NTLM challenge, which the client answers once from the NT hash the session was built with, so the pool adds no login step of its own ([cms-reference](../engineering/cms-reference.md#authentication), found in [T008](T008-cms-ntlm-client.md)).
4. Tools receive `UserContext` and never take a user ID as an argument.

## Acceptance criteria

- [x] Two calls for the same user reuse one session (test). Evidence: `test_two_calls_for_the_same_user_reuse_one_session` in `tests/unit/test_session_pool.py` passes: two `UserContext.cms_get` calls use the same `CmsClient`, the credential source is asked once and the fake CMS sees one login (one NTLM authenticate message). `test_concurrent_first_calls_create_one_session` covers five concurrent first calls.
- [x] An expired session re-authenticates once, then the call succeeds (fake CMS). Evidence: `test_expired_session_reauthenticates_once_then_succeeds` passes: after the fake CMS drops the session, the next call gets the page (200) with exactly one more authenticate message, the same session and no new credential lookup.
- [x] A 401 during re-authentication is not retried (test). Evidence: `test_401_during_reauthentication_is_not_retried` passes: after a simulated password change, the re-authentication sends one authenticate message, gets 401, raises `CmsAuthError` and reports the user to the credential source once (`mark_invalid`). Later calls, including after `SessionPool.close()`, raise without sending any request or looking up credentials again.
- [x] Two users never share a session (test). Evidence: `test_two_users_never_share_a_session` passes: two concurrent users get different `CmsClient`s, each built from its own credentials, and each of the two fake CMSs (one per fake account, each accepting only its own account) sees exactly one login. `test_one_users_401_does_not_affect_another_user` checks that one user's 401 leaves the other user working.

## Blockers

None.

## Open questions

None.
