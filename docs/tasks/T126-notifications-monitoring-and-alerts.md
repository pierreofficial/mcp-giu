---
id: T126
title: Notifications monitoring and alerts
status: In Review
milestone: M14
related_prds: [P13]
related_decisions: [D18]
depends_on: [T117, T124]
pr: "https://github.com/pierreofficial/mcp-giu/pull/301"
issue: 282
---

# T126: Notifications monitoring and alerts

**Related:** [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Engineering:** [operations: monitoring](../engineering/operations.md#monitoring), [operations: alerts](../engineering/operations.md#alerts)  
**Depends on:** [T117](T117-notifier-service-and-scheduler.md), [T124](T124-notifier-infrastructure.md)

## What

Metrics, alerts and runbook steps for the notifier: checks, messages, auth stops, rate-budget use, Telegram errors and Key Vault unwraps.

## Why

A background process that logs in as students must be watched closely; a spike in 401s or unwraps must reach the owner.

## How

1. Log-based metrics: checks per category and result, messages sent, `notify_auth_stopped` per hour, the background share of each budget, Telegram send failures, and unwraps per hour (Key Vault `AuditEvent`).
2. Alerts to the existing Telegram ops relay: notifier down for 10 minutes; a `notify_auth_stopped` spike; unwraps above the expected rate, failing (`notify_unwrap_failed`), or by any identity other than the notifier; a webhook set on the bot (`notify_webhook_set`) or `getUpdates` answering 409 Conflict ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)); Telegram 429s; the background budget at its cap for an hour (capacity).
3. Runbook in operations.md: pause notifications; revoke and rotate the bot token (BotFather `/revoke`, update the secret, restart the notifier); rotate `notifier-vault-key` by re-wrapping ([T114](T114-notifications-key.md), [F9](../engineering/security-review-T111.md#f9-low-planned-key-rotation-silently-stops-everyones-notifications)), and move to RSA 3072 the same way before 2030 ([F15](../engineering/security-review-T111.md#f15-info-confirmed-rsa-2048-in-the-standard-vault)); rotate `notifier-hmac-key` by re-baselining every check silently ([F5](../engineering/security-review-T111.md#f5-medium-planned-fingerprints-are-equal-across-students)).
4. A "suspected notifier compromise" runbook ([F1](../engineering/security-review-T111.md#f1-high-accepted-o1-a-compromised-notifier-can-log-in-as-every-opted-in-student), owner decision O1): set `notifications_paused`; delete every notifications copy in one statement (rehearsed in a test); remove the notifier's role on `notifier-vault-key`; message every linked student, from a new bot token, to change their password from a university PC; keep the audit log.

## Acceptance criteria

- [x] Each alert fires in a test or a dry run (recorded). The app rules in unit tests; the four platform alerts as dry runs of their queries against sample log lines on the Kusto emulator. Firing them on production once is in the [owner checklist](#owner-checklist).
  - `notify_webhook_set`, `notify_poll_conflict`, `notify_unwrap_failed` (one alert per `reason`): `tests/unit/test_alerts.py` (`test_notifier_events_that_alert_at_once`).
  - `notify_auth_stopped_spike`, `notify_send_throttled_spike`: `tests/unit/test_alerts.py` (`test_notifier_spikes_alert_once_within_their_window`).
  - The events they count: `tests/unit/test_notifier_telegram.py` (`test_a_409_on_get_updates_is_logged_as_a_conflict`, `test_429_waits_retry_after_then_sends`, and T117's `test_a_set_webhook_is_logged`); `notify_budget`: `tests/unit/test_rate_budget.py` (`test_the_notifier_logs_its_background_use_every_report`) and `tests/integration/test_shared_rate_budget.py`.
  - The four log alerts, `tests/integration/test_notifier_alert_queries.py` (17 tests; they run each file of `infra/modules/notifier-alerts/` with `let` tables of sample lines, so set `KUSTO_EMULATOR_URL`, otherwise skipped). Each has a firing and a quiet case:
    - notifier down: `test_notifier_down_fires_without_a_recent_heartbeat` (no lines, or only old ones), `test_notifier_down_is_quiet_while_the_heartbeat_arrives`;
    - budget at the cap: `test_budget_at_cap_fires_for_the_upstream_full_all_hour`, `test_budget_at_cap_counts_requests_that_gave_up`, `test_budget_at_cap_is_quiet_after_5_minutes_below_the_cap`, `test_budget_at_cap_is_quiet_without_an_hour_of_lines`;
    - unwrap by another identity or refused: `test_an_unwrap_by_another_identity_fires` (both object ID columns), `test_a_refused_unwrap_by_the_notifier_fires`, `test_unwraps_by_the_notifier_raise_nothing`, `test_unwraps_before_the_window_are_left_to_their_own_check`;
    - unwraps above the expected rate: `test_unwraps_above_the_expected_rate_fire`, `test_unwraps_with_no_rounds_fire_above_the_slack`, `test_unwraps_the_rounds_explain_raise_nothing`.
- [x] The runbook steps are in operations.md and were tried once: [Notifier runbooks](../engineering/operations.md#notifier-runbooks) (pause; [leaked bot token](../engineering/operations.md#leaked-bot-token); [rotating the notifier hmac key](../engineering/operations.md#rotating-the-notifier-hmac-key); RSA 3072 in [rotating the notifications key](../engineering/operations.md#rotating-the-notifications-key)). Tried against Postgres in tests, not on production: the hmac rotation in `tests/integration/test_notifier_runbooks.py` (`test_a_new_hmac_key_alone_would_message_every_item`, `test_rebaselining_makes_the_new_hmac_key_silent`, `test_the_rebaseline_command_runs_only_with_notifications_paused`). Bot token and key rotations were already tried in T117 and T114 tests. A production try is in the [owner checklist](#owner-checklist).
- [x] The compromise runbook was rehearsed once, and the delete-all statement leaves no copy (test): [Suspected notifier compromise](../engineering/operations.md#suspected-notifier-compromise). `tests/integration/test_notifier_runbooks.py` (`test_one_statement_deletes_every_copy_and_keeps_the_links`: no `notifier_vault` row is left, `pending`, `on` and `auth_stopped` become `off`, other states and Telegram links stay; `test_the_command_runs_only_with_yes_and_notifications_paused`). Rehearsing steps 1 to 4 on production is in the [owner checklist](#owner-checklist).

### How it was built

- **Metrics** are the notifier's log events, with queries in [operations: Notifier metrics](../engineering/operations.md#notifier-metrics-t126). Two events are new:
  - `notify_budget`, every minute per upstream ([`notify/service.py`](../../src/giu_cms_mcp/notify/service.py) `BudgetReport`), from new counters in [`cms/rate_budget.py`](../../src/giu_cms_mcp/cms/rate_budget.py) (`take_background_stats`: slots taken, slots that waited, requests that gave up). It is also the notifier's heartbeat, logged whatever the switches, so "down" means the process is down, not paused.
  - In [`notify/telegram.py`](../../src/giu_cms_mcp/notify/telegram.py), `notify_send_throttled` on a 429 and `notify_poll_conflict` on a 409 from `getUpdates`.
- **App rules** ([`alerts.py`](../../src/giu_cms_mcp/alerts.py)) write the usual `alert` line, so they reach the owner through the existing log alert and action group: `notify_webhook_set`, `notify_poll_conflict` and `notify_unwrap_failed` at once; `notify_auth_stopped` (5 an hour) and `notify_send_throttled` (5 in 10 minutes) as spikes.
- **Platform alerts** ([`infra/modules/alerts.bicep`](../../infra/modules/alerts.bicep)): four `scheduledQueryRules` for what the notifier can't report itself. Their queries are in `infra/modules/notifier-alerts/*.kql`, loaded with `loadTextContent`, so the tests run the same text:
  - notifier down (no `notify_budget` for 10 minutes);
  - budget at the cap for an hour;
  - an unwrap on `notifier-vault-key` by another identity, or refused or failed (Key Vault `AuditEvent`);
  - more unwraps in an hour than `notify_round` and `notify_rewrap_done` explain.

  They are created only with `notificationsLive` (`deployNotifier` and `notifierSecretsReady`), so merging changes nothing in production. [`keyvault.bicep`](../../infra/modules/keyvault.bicep) outputs the notifier's principal ID for the query. Cost once on: about $4 a month (two rules every 5 minutes at $1.50, two every 15 at $0.50).
- **Runbook commands** ([`notifications_cli.py`](../../src/giu_cms_mcp/notifications_cli.py)). Both need `--yes` and refuse unless notifications are paused. They run in `web`, whose role has DML on every table.
  - `mcp-giu notifications delete-all-copies`: one statement (`DELETE_ALL_COPIES` in [`store/notifications.py`](../../src/giu_cms_mcp/store/notifications.py)).
  - `mcp-giu notifications rebaseline`: `forget_everything_seen`. A new `notifier-hmac-key` alone makes every stored fingerprint unmatchable, so the next round would message every student about every item; the test shows it. After the rebaseline each check's next run is a silent baseline. `notify_seen_feed` isn't keyed and is kept.
- No migration.

### Owner checklist

These need production with the notifier on, so they were not done here. The steps are in [operations](../engineering/operations.md#before-relying-on-the-runbooks-owner-once-the-notifier-is-on).

- [ ] After the Infra run that turns the notifier on, the four `alert-unimcp-prod-notifier-*` rules exist and are enabled.
- [ ] `down` and `unwrap-by-other` fired once on production (stop the notifier 15 minutes; unwrap once by hand), and one app rule's `alert` reached the action group.
- [ ] The hmac rotation was tried once with a test student.
- [ ] The compromise runbook, steps 1 to 4, was rehearsed with only test students linked.

## Blockers

None. [T117](T117-notifier-service-and-scheduler.md) and [T124](T124-notifier-infrastructure.md) are merged.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The spec sends alerts "to the existing Telegram ops relay"; no such relay exists yet (the action group is email only, [wiring](../engineering/operations.md#wiring-the-channels-at-deploy-time)) | Open | The notifier's alerts use the same action group as every other alert, so they reach Telegram once the relay is added there; nothing in T126 depends on it. The relay is the launch checklist's "every channel" item, planned in [T128](T128-ops-alerts-to-telegram.md). |
| Q2 | "Fires in a dry run", "tried once" and "rehearsed" on production | Open | Covered by tests and emulator dry runs here; the production part waits until the notifier is on ([owner checklist](#owner-checklist)). |