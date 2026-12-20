---
id: T056
title: Hosted UserContext and re-authentication
status: Done
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T054, T009]
pr: "https://github.com/pierreofficial/mcp-giu/pull/131"
issue: 57
---

# T056: Hosted UserContext and re-authentication

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [architecture: tool call flow](../engineering/architecture.md#tool-call-flow), [security: lockout protection](../engineering/security.md#lockout-protection)  
**Depends on:** [T054](T054-nt-hash-vault.md), [T009](T009-user-context-session-pool.md)

## What

In hosted mode, build `UserContext` from the access token and vault entry, re-authenticate expired CMS sessions from the vault, and on the first 401 invalidate all of that student's entries and return `auth_invalid`.

## Why

Students should never notice session expiry, and a changed password must not lock their account ([P07](../prd/P07-student-login-and-onboarding.md) R6, R9).

## How

1. Implement the vault credential source for the session pool ([T009](T009-user-context-session-pool.md)).
2. Keep one shared CMS session per student across all their connections. Whichever connection makes a request while it is expired logs in again with its own vault entry (Q2).
3. On the first CMS 401, mark all of that username's vault entries and connections invalid at once and return `auth_invalid`; nothing is retried (Q1).
4. Update `last_used_at` for the 90-day expiry.
5. When a student reconnects (a successful sign-in on the login page, [T053](T053-login-page.md)), reset the pool for them: drop the refused state and the old CMS session, so the next request logs in once with the new vault entry.

## Acceptance criteria

- [x] Two test accounts work side by side and can't see each other's data (M6 milestone check). Evidence: `tests/unit/test_hosted_user_context.py::test_two_students_work_side_by_side_and_see_only_their_own_data` runs six concurrent requests from two students' tokens against two fake CMSes with different home pages: each gets only their own page, and each CMS sees one login, as its own student. `test_a_token_runs_only_as_its_own_student`: a token can't open credentials for another user ID, and a token that isn't this server's gets `auth_invalid` without a vault read or CMS request. Fake CMS only; not tried with two live accounts.
- [x] Session expiry re-authenticates silently (fake CMS). Evidence: `test_session_expiry_reauthenticates_silently` drops the fake CMS session between calls; the second call returns the page after one new NTLM login and invalidates nothing. `test_an_expired_shared_session_logs_in_with_the_callers_entry` shows the connection that hits the expiry logs in with its own vault entry (Q2).
- [x] Two connections of one student share one CMS session (test). Evidence: `test_two_connections_of_one_student_share_one_cms_session` (four alternating calls: one login, one pooled session, and every request opens its own connection's entry, which updates `last_used_at`) and, with the real vault and OAuth tokens, `tests/integration/test_vault_source.py::test_connections_share_a_session_and_the_first_401_ends_them_all`.
- [x] The first 401 invalidates all of that student's entries and connections; no other connection sends a login afterwards (test). Evidence: `test_the_first_401_invalidates_every_connection_and_nothing_logs_in_again` runs six concurrent requests from two connections after a password change: one failed login, one `invalidate_user`, every entry invalid, and no request from either connection afterwards, even from a new pool (after a restart). The integration test checks the same against Postgres: both connections `invalid`, no vault entries left. `tests/unit/test_session_pool.py::test_concurrent_401s_report_once_and_send_one_failed_login` covers the pool alone.
- [x] Reconnecting resets the student's pool state (test). Evidence: `test_a_reconnect_resets_the_students_session` signs in again with the new password and resets the pool: the next three requests log in once with the new entry, and the old connection still gets `auth_invalid` without refusing the new one. `tests/unit/test_login_page.py::test_a_sign_in_resets_the_students_cms_session` shows the login page calls the hook with the student's user ID only after a completed sign-in; `test_a_failing_sign_in_hook_still_signs_in` shows a failing hook is logged without the username and doesn't fail the sign-in. `web.main` passes `SessionPool.reset` as the hook.
- [x] Vault errors become clear tool errors without secrets (test). Evidence: `test_an_unusable_connection_must_reconnect_without_a_cms_request` (revoked, wrong key, deleted) and `test_an_invalidated_connection_says_to_update_the_password` return `auth_invalid` without a CMS request, and neither the error nor the logs hold the username, password, NT hash or connection key.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | With several connections, should the first 401 for a username invalidate all of that username's entries, so only one bad attempt reaches the CMS? ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)) | Answered | Yes. The first CMS 401 invalidates all of that username's vault entries and connections at once. (2026-12-19) |
| Q2 | Is the one live CMS session shared across a student's connections, and which connection's entry re-authenticates it? ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points)) | Answered | Yes. One shared CMS session per user across connections; whichever connection makes a request while it is expired logs in again. (2026-12-19) |
