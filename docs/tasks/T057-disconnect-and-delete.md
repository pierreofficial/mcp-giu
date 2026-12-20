---
id: T057
title: Disconnect and data deletion
status: Done
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T054, T055]
pr: "https://github.com/pierreofficial/mcp-giu/pull/133"
issue: 58
---

# T057: Disconnect and data deletion

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [design-system: disconnect pages](../engineering/design-system.md#disconnect-pages), [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T054](T054-nt-hash-vault.md), [T055](T055-login-attempt-limiter.md)

## What

Disconnect or logout deletes that connection's vault entry and revokes its tokens; add a "disconnect all devices" page; removing a student's last connection deletes all their personal data.

## Why

Students must be able to disconnect and delete their data ([P07](../prd/P07-student-login-and-onboarding.md) R11, R13, [P08](../prd/P08-privacy-and-trust.md)).

## How

1. Revocation deletes the vault entry and tokens for that connection only.
2. Add a "disconnect all devices" page (Q1): the student enters their username and password, checked with one CMS request through the login limiter ([T055](T055-login-attempt-limiter.md)); on success every connection of that student is revoked. It works without the AI client, for example after losing a phone. Follow [design-system](../engineering/design-system.md#disconnect-pages).
3. When a student's last connection is removed (disconnect, disconnect all, or 90 days unused), delete all their personal data: the `users` row, per-user cache, announcement history, file access records, search rows and sync state. Keep the shared file cache (Q2).

## Acceptance criteria

- [x] Disconnecting one connection leaves others working (test). Evidence: `tests/integration/test_disconnect.py::test_disconnecting_one_connection_leaves_the_others_working` revokes one of a student's two connections at `/revoke`, with the provider hook wired as in `web.main` (`Disconnector.connection_revoked`): its access and refresh tokens stop working, its row, vault entry and tokens are deleted, the student's other connection and another student's still load their tokens and open their entries, and the student's shared CMS session is reset (once). `tests/unit/test_disconnect_page.py::test_every_disconnect_resets_the_students_cms_session` and `test_a_failing_reset_does_not_undo_the_disconnect` cover the reset hook.
- [x] The disconnect-all page revokes every connection of the student after a correct username and password (test). Evidence: `tests/integration/test_disconnect.py::test_the_disconnect_page_revokes_every_connection` posts the page from a plain browser (no AI app) with the real `PostgresLoginLimiter` and the fake CMS: one NTLM login, a `succeeded` attempt, both connections' tokens and entries gone, the user gone, another student untouched, and the CMS session reset. `tests/unit/test_disconnect_page.py::test_the_right_password_disconnects_every_device` checks the same flow and the confirmation "All devices disconnected. Your stored data is deleted."; `test_a_student_without_connections_sees_the_same_confirmation`, `test_a_post_from_another_site_is_refused` (403 without the browser's cookie token), `test_a_failed_disconnect_says_nothing_changed`, `test_the_password_is_never_logged` and `test_the_page_is_accessible_and_strict` cover the rest of the page.
- [x] A wrong password on that page revokes nothing and counts toward the login limits (test). Evidence: `tests/integration/test_disconnect.py::test_a_wrong_password_disconnects_nothing_and_counts_toward_the_limits`: one NTLM login, a `wrong_credentials` row in `login_attempts` under the student's username key, and the connection still works. `tests/unit/test_disconnect_page.py::test_a_wrong_password_disconnects_nothing_and_counts`, `test_a_blocked_attempt_never_reaches_the_cms` (429 with `Retry-After`, no CMS request) and `test_a_failing_limiter_refuses_the_attempt` (503) show the page uses the same limiter flow as the login page (`FormPage._checked`, shared with `LoginPage`).
- [x] After the last connection is removed, no row for that student remains in per-user tables, and shared `files` and `file_pages` rows are untouched (test). Evidence: `tests/integration/test_disconnect.py::test_after_the_last_connection_no_personal_data_remains` disconnects both of a student's connections, then scans every row of every table: none mentions the student's user ID or connection IDs, another student remains, and the `files` and `file_pages` counts are unchanged. `test_every_per_user_table_is_deleted_with_its_user` checks the schema: every foreign key to `users` or `connections` is `ON DELETE CASCADE`, and every table with a `user_id` or `connection_id` column has one, so future per-user tables (cache, announcement history, file access, search, sync state) are covered. `test_connections_unused_for_90_days_expire_with_the_students_data` checks the 90-day path (`store.vault.delete_expired_connections`, for the worker in T058) deletes the student's data and keeps the file cache. No migration was needed: the per-user tables listed in How step 3 don't exist yet.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How does a student who lost access to their AI client (for example a lost phone) disconnect or delete their data? The disconnect page design is also open ([P07](../prd/P07-student-login-and-onboarding.md#open-questions), [design-system](../engineering/design-system.md#disconnect-pages)). | Answered | Add a "disconnect all devices" page: the student re-enters username and password, which revokes all their connections. (2026-12-19) |
| Q2 | When a student's last connection is deleted or expires, is all their data (username, per-user cache, history) deleted? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered | Yes. Delete all personal data when the last connection is removed; keep the shared file cache. (2026-12-19) |
