---
id: T123
title: Password expiry estimate, warnings and AI reply note (level 2)
status: In Review
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18]
depends_on: [T122, T115]
pr: "https://github.com/pierreofficial/mcp-giu/pull/304"
issue: 279
---

# T123: Password expiry estimate, warnings and AI reply note (level 2)

**Related:** [P13](../prd/P13-telegram-notifications.md), [P07](../prd/P07-student-login-and-onboarding.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T122](T122-password-stopped-alert.md), [T115](T115-telegram-link-flow.md)

## What

After a student signs in again following a 401, the server estimates when the password expires next, warns on Telegram 7, 3 and 1 days before, adds a short note to AI tool replies in the last days, and re-arms notifications ([P13](../prd/P13-telegram-notifications.md) R24–R28).

## Why

Students can only change the password from a university PC, so a few days' warning saves them from losing GIU MCP when they need it.

## How

1. On a successful sign-in with `users.cms_auth_failed_at` or `users.portal_auth_failed_at` set: set `users.password_changed_at` to the last successful login before the 401 (Q1), clear both flags, and, if Telegram is still linked, write a new copy ([T114](T114-notifications-key.md)) and send "✅ Notifications are back on." to the linked chat. Re-arm only from `auth_stopped`, never from `off`.
2. Config settings `password_cycle_days` (default 30, Q2) and `password_note_days` (3).
3. The notifier sends the 7, 3 and 1 day warnings once each per estimate, through the sent log.
4. `web` adds the note of P13 R27 to tool replies, at most once an hour per connection (Q3), for every student with an estimate in the window.
5. No estimate, warning or note before the first observed change, or when the estimate is stale (P13 R28).
6. Whenever a sign-in would re-arm notifications, the consent page says "Telegram notifications will turn back on" with a box, ticked, that the student can untick ([F12](../engineering/security-review-T111.md#f12-low-planned-re-arming-at-sign-in-is-silent)).

## Acceptance criteria

- [x] A sign-in after a 401 records the estimate and re-arms notifications without relinking (test): `tests/integration/test_telegram_link_service.py` (`test_a_sign_in_after_a_401_turns_notifications_back_on_when_confirmed`: `password_changed_at` becomes the last login before the 401, the flags are cleared, the copy is written, the state is `on`, the schedule is back and `rearmed_at` is set, with the same chat), `tests/integration/test_notifier_copy_store.py` (`test_signing_in_again_rearms_only_auth_stopped_and_linked`), `tests/integration/test_password_expiry_warnings.py` (`test_back_on_goes_once_per_re_arm_even_in_quiet_hours`, `test_no_back_on_after_the_window_or_when_not_on`), and `tests/integration/test_notifier_grade_rounds.py` (`test_distinctive_values_reach_no_message_and_no_log`, now `test_distinctive_values_reach_no_log_and_only_an_opted_in_message`: after a re-arm the round sends "✅ Notifications are back on." and one catch-up summary).
- [x] Warnings go out at 7, 3 and 1 days, once each (test with a fake clock): `tests/integration/test_password_expiry_warnings.py` (`test_the_warning_goes_7_3_and_1_days_before_once_each`, `test_a_new_estimate_warns_again`, `test_a_missed_stage_is_skipped_not_sent_late`, `test_no_warning_without_an_estimate_a_link_or_notifications_on`, `test_the_warning_waits_for_the_end_of_quiet_hours`, `test_the_services_queue_and_record_once_sent`), `tests/unit/test_password_expiry.py` (the estimate, staleness, the stage and the text with the Cairo date).
- [x] The note appears only in the window and at the agreed frequency (test): `tests/unit/test_password_expiry.py` (`test_the_note_is_added_once_an_hour_per_connection`, `test_no_note_outside_the_window_and_the_estimate_is_rechecked`, `test_no_note_without_an_estimate`, and `test_tool_replies_carry_the_note_and_a_failure_changes_nothing` through the MCP client).
- [x] The consent page shows the re-arm line only when a re-arm would happen, and unticking it leaves notifications stopped; a student who turned notifications `off` is never re-armed (tests): `tests/unit/test_login_page.py` (`test_signing_in_after_a_401_asks_to_turn_notifications_back_on`, `test_an_unticked_rearm_box_leaves_notifications_stopped`, `test_no_rearm_page_unless_notifications_were_stopped`, `test_only_the_signing_in_browser_can_turn_notifications_back_on`, `test_an_abandoned_rearm_page_lapses`), `tests/integration/test_telegram_link_service.py` (`test_only_notifications_stopped_by_a_401_are_turned_back_on` for no state, `off` and `pending`; `test_an_unlinked_stopped_student_is_not_turned_back_on`).

### How it was built

- **Estimate** ([`auth/password_expiry.py`](../../src/giu_cms_mcp/auth/password_expiry.py)): `estimate_expiry` is `users.password_changed_at` plus `PASSWORD_CYCLE_DAYS` (default 30), with the days left rounded up; none before the first observed change or once the expiry is more than a cycle in the past (R28). `password_changed_at` was already set by `record_sign_in` ([T113](T113-notifications-data-model.md)) from the `last_auth_ok_at` that [T122](T122-password-stopped-alert.md) records. Config: `load_password_cycle` ([`config.py`](../../src/giu_cms_mcp/config.py)), `PASSWORD_CYCLE_DAYS` and `PASSWORD_NOTE_DAYS` (default 3).
- **Re-arm with consent** ([`web/login.py`](../../src/giu_cms_mcp/web/login.py), [`auth/telegram_link.py`](../../src/giu_cms_mcp/auth/telegram_link.py), [`auth/notifier_vault.py`](../../src/giu_cms_mcp/auth/notifier_vault.py)): after the authorization succeeds, `TelegramNotifications.rearm_offer` checks for `auth_stopped` with a linked chat and, only then, builds the new copy from the credentials of this sign-in. The page "Telegram notifications will turn back on" has the box ticked; the offer waits in memory (for the authorization code's lifetime) tied to this browser by the login CSRF cookie. Ticked: `rearm` calls `rearm_copy`, which in one transaction writes the copy, sets `on` and `users.rearmed_at`, and syncs the schedule. Unticked, abandoned, another browser or a failure: notifications stay stopped and the student still returns to the AI app. `off`, `pending` and unlinked students never see the page. The re-arm page comes before the Telegram link page.
- **Migration `0022`**: `users.rearmed_at` (timestamptz null). The notifier role gets `SELECT` only on it ([`store/notifier_role.py`](../../src/giu_cms_mcp/store/notifier_role.py)).
- **"Back on"** ([`notify/back_on.py`](../../src/giu_cms_mcp/notify/back_on.py)): `messages.BACK_ON` to the linked chat once per re-arm (keyed by `rearmed_at` in `notify_sent_log`), not held by quiet hours, and not after a day. `BackOnMessages` queues it every minute and a round queues it first, so it comes before the catch-up; the send queue refuses the second copy.
- **Catch-up summary** ([`notify/round.py`](../../src/giu_cms_mcp/notify/round.py)): in the first round after a re-arm, the news of categories last checked before `rearmed_at` is held and sent at the end as one message: the item's own message if there is one, else `messages.rearm_summary` ("📢 While notifications were stopped: N updates…", course names only, P13 R20). Nothing is sent if a 401 stopped the round again.
- **Warnings** ([`notify/password_expiry.py`](../../src/giu_cms_mcp/notify/password_expiry.py), [`notify/service.py`](../../src/giu_cms_mcp/notify/service.py)): `due_password_warnings` gives linked `on` students outside quiet hours the smallest of the 7, 3 and 1 day stages reached, once per (stage, estimated expiry) in the sent log, so a stage missed while the notifier was down is skipped rather than sent late, and a new estimate warns again. `PasswordExpiryWarnings` runs every minute like `PasswordAlerts`. Text: `messages.password_expiry_warning` (R26, with the Cairo date). The password texts are plain functions, not templates, because "password" is a forbidden slot word.
- **AI reply note** ([`server.py`](../../src/giu_cms_mcp/server.py), [`web/app.py`](../../src/giu_cms_mcp/web/app.py)): in hosted mode, `PasswordNotes` adds the R27 line as a last text block to a successful tool reply, at most once an hour per OAuth connection (`GiuAccessToken.connection_id`), reading `password_changed_at` at most every 10 minutes per connection while no note is due. In memory, so a restart can repeat it once. A failure is logged (`password_note_failed`) and the reply goes back unchanged. Dev mode has no note.
- **T121**: the distinctive-values test now also turns notifications back on and checks "back on" and the summary of all three grade categories.

Known limitation: if the first check of a category after a re-arm fails, that category's news is no longer held for the summary and is sent as usual by the next successful check.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Estimate from the last successful login before the 401 (never late, proposed) or from the 401 time | Answered | Coordinator, 2026-12-22: the last successful login before the 401, so warnings are never late ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22)). |
| Q2 | Default cycle: 30 days, the same for every student? | Answered | Coordinator, 2026-12-22: a config setting, default 30. |
| Q3 | Note frequency: at most once an hour per connection (proposed), once a day, or on every reply | Answered | Coordinator, 2026-12-22: at most once an hour per connection. |
