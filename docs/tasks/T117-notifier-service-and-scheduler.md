---
id: T117
title: Notifier service and scheduler
status: Blocked
milestone: M14
related_prds: [P13]
related_decisions: [D18, D09]
depends_on: [T114, T116]
pr: ""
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

- [ ] Against a fake CMS, a fake portal and a fake Telegram API, due checks run, a new item sends one message, and a repeated run sends nothing (tests).
- [ ] `notifications_paused` and the kill switches stop the notifier within one round (tests).
- [ ] Two notifier instances never check the same student at once (test).
- [ ] A first new seat switches every student's seat checks to 15 minutes, and 3 quiet days switch them back (test with a fake clock).
- [ ] No check runs in a student's quiet hours, and a change made during them is found and sent after they end; a failed send is found again at the next check (tests).
- [ ] The notifier refuses a file or download URL (allow-list test).
- [ ] A log line with a bot token is scrubbed (log test); a webhook set on the fake Telegram API logs `notify_webhook_set` (test).

## Blockers

Waits for [T114](T114-notifications-key.md) and [T116](T116-shared-rate-budget.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How results season and "seats being published" are detected: dates the owner sets, the portal service status, or a change seen in the last days | Answered | Coordinator, 2026-12-22: fixed cadences by default; the faster cadence starts only after the notifier finds the first new item in that category, and stops after a quiet window. No calendar guessing ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.1). |
| Q2 | Keep NTLM sessions warm between rounds, or log in each round ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#open-points) open point 2) | Open |  |
