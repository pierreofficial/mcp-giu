---
id: T126
title: Notifications monitoring and alerts
status: Blocked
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
2. Alerts to the existing Telegram ops relay: notifier down for 10 minutes; a `notify_auth_stopped` spike; unwraps above the expected rate or by any identity other than the notifier; Telegram 429s; the background budget at its cap for an hour (capacity).
3. Runbook in operations.md: pause notifications, rotate the bot token, rotate `notifier-vault-key` (each student re-arms at their next sign-in), delete all copies at once.

## Acceptance criteria

- [ ] Each alert fires in a test or a dry run (recorded).
- [ ] The runbook steps are in operations.md and were tried once.

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
