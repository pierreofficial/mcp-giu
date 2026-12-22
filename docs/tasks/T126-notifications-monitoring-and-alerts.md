---
id: T126
title: Notifications monitoring and alerts
status: In Progress
milestone: M14
related_prds: [P13]
related_decisions: [D18]
depends_on: [T117, T124]
pr: ""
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

- [ ] Each alert fires in a test or a dry run (recorded).
- [ ] The runbook steps are in operations.md and were tried once.
- [ ] The compromise runbook was rehearsed once, and the delete-all statement leaves no copy (test).

## Blockers

Waits for [T117](T117-notifier-service-and-scheduler.md) and [T124](T124-notifier-infrastructure.md).

## Open questions

None.
