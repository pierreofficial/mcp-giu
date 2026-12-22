---
id: T117
title: Notifier service and scheduler
status: In Review
milestone: M14
related_prds: [P13]
related_decisions: [D18, D09]
depends_on: [T114, T116]
pr: "https://github.com/pierreofficial/mcp-giu/pull/296"
issue: 273
---

# T117: Notifier service and scheduler

**Related:** [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [architecture](../engineering/architecture.md), [cms-reference: politeness](../engineering/cms-reference.md#politeness)  
**Depends on:** [T114](T114-notifications-key.md), [T116](T116-shared-rate-budget.md)

## What

`mcp-giu notifier` runs the due checks for opted-in students and sends Telegram messages, with dedup, summaries, quiet hours and the pause switches ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decisions 3 and 4).

## Why

Every check category ([T118](T118-cms-feed-notifications.md) to [T121](T121-grade-notifications.md)) plugs into this loop.

## How

1. A new entry point `mcp-giu notifier` that loads only what it needs: its own database URL (`unimcp_notifier`, [T113](T113-notifications-data-model.md)), the bot token (in a `Secret` type), `notifier-hmac-key` and the Key Vault key ID.
2. Scheduler: claim due `notify_schedule` rows with `FOR UPDATE SKIP LOCKED`; pick only students with `notify_state = 'on'` who are not in their quiet hours; group a student's due categories into one round (one unwrap, one session); take the per-student lock; run each category's check; set `next_run_at` with jitter so students are spread evenly. Cadences are settings (P13 R9–R15). Exam seats and the transcript switch to their faster cadence after the first new item is found for any student, and back after the quiet window (default 3 days); keep the last-new-item time per category in the `notify_fast` setting (Q1, D18 decision 4.1). The rate budget always wins over the cadence.
3. Before any login, check `notifications_paused`, `cms_paused`, `portal_paused` and the student's per-system auth flags under the per-student advisory lock (D18 decision 2.4, [T122](T122-password-stopped-alert.md)). On a 401, hand over to [T122](T122-password-stopped-alert.md).
4. Check framework: each category returns items with a stable key and a fingerprint (HMAC with `notifier-hmac-key`). The framework does the baseline, comparison, summary (more than 5 items), dedup log and quiet hours (P13 R16–R21). No check runs for a student during their quiet hours; the first check after them finds what changed. Fingerprints and the sent-log row are written only after the send succeeds, and retries stay in memory, so no message text is stored ([F6](../engineering/security-review-T111.md#f6-low-planned-held-and-retried-messages-need-storage-that-the-data-model-forbids)).
5. Telegram: long polling for commands; a send queue of at most 1 a second per chat and 25 a second overall; retries with back-off for up to 1 hour (P13 R32).
6. Message templates in one module; a test checks that no template has a slot for a grade value.
7. Log events without content: `notify_check` (category, result, duration), `notify_sent` (category), `notify_auth_stopped`.
8. A narrower allow-list for the notifier: only the pages of D18 decision 3.3, no file or download path ([F1](../engineering/security-review-T111.md#f1-high-accepted-o1-a-compromised-notifier-can-log-in-as-every-opted-in-student)).
9. Add the bot token pattern (`bot<digits>:` then 35 or more of `[A-Za-z0-9_-]`, and the bare `<digits>:<35+>` form) to `_SECRET_PATTERNS` in `logs.py`. At start-up and every hour, call `getWebhookInfo` and log an error (`notify_webhook_set`) if a webhook is set ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)).

## Acceptance criteria

- [x] Against a fake CMS, a fake portal and a fake Telegram API, due checks run, a new item sends one message, and a repeated run sends nothing (tests): `tests/integration/test_notifier_rounds.py` (`test_due_checks_run_and_a_new_item_is_sent_once`, `test_a_round_logs_in_once_per_system`), `tests/unit/test_notifier_telegram.py` (`test_an_event_already_queued_is_not_queued_again`).
- [x] `notifications_paused` and the kill switches stop the notifier within one round (tests): `tests/integration/test_notifier_rounds.py` (`test_nothing_is_claimed_while_notifications_or_the_cms_are_paused`, `test_a_portal_pause_leaves_only_the_cms_categories`, `test_a_pause_during_a_round_stops_it_before_any_request`, `test_a_portal_pause_during_a_round_skips_only_the_portal_checks`), `tests/unit/test_notifier_telegram.py` (`test_nothing_is_sent_while_paused`).
- [x] Two notifier instances never check the same student at once (test): `tests/integration/test_notifier_rounds.py` (`test_a_student_another_instance_is_checking_is_left_alone`, `test_concurrent_claims_never_overlap`, `test_claimed_checks_are_leased`).
- [x] A first new seat switches every student's seat checks to 15 minutes, and 3 quiet days switch them back (test with a fake clock): `tests/integration/test_notifier_rounds.py` (`test_a_new_exam_seat_pulls_every_student_in_then_lets_go`), `tests/unit/test_notifier_messages_round.py` (`test_the_fast_cadence_holds_for_three_quiet_days`).
- [x] No check runs in a student's quiet hours, and a change made during them is found and sent after they end; a failed send is found again at the next check (tests): `tests/integration/test_notifier_rounds.py` (`test_a_change_in_quiet_hours_is_sent_after_them`, `test_a_failed_send_is_found_again_by_the_next_check`).
- [x] The notifier refuses a file or download URL (allow-list test): `tests/unit/test_notifier_allow_list.py` (`test_everything_else_is_refused`, `test_no_rule_names_a_file`, `test_a_blocked_request_is_logged_and_never_sent`).
- [x] A log line with a bot token is scrubbed (log test); a webhook set on the fake Telegram API logs `notify_webhook_set` (test): `tests/unit/test_notifier_telegram.py` (`test_the_token_is_scrubbed_from_log_lines`, `test_a_set_webhook_is_logged`).

### How it was built

- `mcp-giu notifier` ([`notify/service.py`](../../src/giu_cms_mcp/notify/service.py)) reads only [`NotifierSettings`](../../src/giu_cms_mcp/notify/settings.py): `DATABASE_URL` (the role `unimcp_notifier`), `TELEGRAM_BOT_TOKEN`, `NOTIFIER_HMAC_KEY`, the key settings of [T114](T114-notifications-key.md), `SITE_URL`, the cadences (`NOTIFY_<CATEGORY>_MINUTES`, `NOTIFY_FAST_QUIET_DAYS`) and the rate caps (`NOTIFY_*_RPS`). It refuses every `GIU_*` variable except the shared caps `GIU_CMS_GLOBAL_RPS` and `GIU_PORTAL_GLOBAL_RPS`. At start-up, under the advisory lock, it runs `check_deployed_key` and `rewrap_copies`.
- Loops: the round loop, long polling, the send queue, and an hourly job for `getWebhookInfo` and the connection-expiry warnings.
- [T115](T115-telegram-link-flow.md)'s handlers are wired directly:
  - each `message` update goes to `BotCommands.handle`, and the replies go through the send queue as plain text;
  - a 403 calls `BotCommands.chat_blocked`;
  - `due_expiry_warnings` runs in the hourly job, and `record_sent` is written only after the send succeeds.
  - `messages.BACK_ON` is left for [T123](T123-password-expiry-estimate.md).
  - Tests: `tests/integration/test_notifier_service.py`.
- Scheduler ([`notify/scheduler.py`](../../src/giu_cms_mcp/notify/scheduler.py)): claims due rows with `FOR UPDATE SKIP LOCKED` and leases them. **Ride-along:** a check due within a quarter of its cadence, on a system the round already logs in to, is claimed with the due ones.
  - Measured with a simulation of 100 students over 7 days (default cadences, 00:00–07:00 quiet hours). Per student and hour, before → after:
    - CMS logins 7.96 → 4.13 (−48%);
    - portal logins 3.21 → 1.05 (−67%);
    - checks 11.20 → 11.68 (+4%).
  - Tests: `test_checks_due_soon_on_the_same_system_ride_along`, `test_a_portal_check_carries_the_next_portal_check`, `test_checks_due_soon_are_not_claimed_on_their_own`.
- Checks plug in through `registered_checks()` in [`notify/checks.py`](../../src/giu_cms_mcp/notify/checks.py); [T118](T118-cms-feed-notifications.md) to [T121](T121-grade-notifications.md) add them. Until then a due category waits one cadence without a login.
- No migration.
- Infra (all behind `deployNotifier` and `notifierSecretsReady`, both `false` in production): see the [infra README](../../infra/README.md#notifier):
  - the `notifierPublicKey` and `notifierKeyVersion` parameters give both apps `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION`. The public key isn't a secret; `scripts/azure-bootstrap.sh notifier-key` prints both values;
  - the notifier runs, and `web` gets `NOTIFICATIONS_ENABLED=true`, only once both are set (output `notificationsLive`);
  - the notifier gets `SITE_URL`, `NOTIFIER_VAULT_KEY_ID` and the rate caps;
  - Key Vault Crypto User is scoped to `notifier-vault-key` only.

## Blockers

None. [T114](T114-notifications-key.md), [T115](T115-telegram-link-flow.md) and [T116](T116-shared-rate-budget.md) are merged.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How results season and "seats being published" are detected: dates the owner sets, the portal service status, or a change seen in the last days | Answered | Coordinator, 2026-12-22: fixed cadences by default; the faster cadence starts only after the notifier finds the first new item in that category, and stops after a quiet window. No calendar guessing ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.1). |
| Q2 | Keep NTLM sessions warm between rounds, or log in each round ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#open-points) open point 2) | Decided | Log in each round; no session is kept between rounds. A warm NTLM session is a live credential kept outside a round, which D18 decision 1.6 rules out (nothing unwrapped is kept). It would also hide the 401 that [T122](T122-password-stopped-alert.md) needs. Ride-along (above) keeps the extra logins low: about 4.1 CMS and 1.1 portal logins per student an hour. |
