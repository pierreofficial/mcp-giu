---
id: T124
title: Notifier infrastructure
status: Blocked
milestone: M14
related_prds: [P13]
related_decisions: [D18, D15]
depends_on: [T111]
pr: ""
issue: 280
---

# T124: Notifier infrastructure

**Related:** [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: Azure resources](../engineering/operations.md#azure-resources), [operations: deployment](../engineering/operations.md#deployment)  
**Depends on:** [T111](T111-d18-security-review.md)

## What

Bicep and the deploy workflow add the `unimcp-notifier` Container App, its identity, the `notifier-vault-key` key and the notifier's secrets, with the least permissions ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 3).

## Why

Only a separate identity may unwrap the notifications copies.

## How

1. Container App `unimcp-notifier`: same image, command `mcp-giu notifier`, min 1 and max 1 replica, no ingress, 0.25 vCPU and 0.5 GiB.
2. User-assigned identity `id-unimcp-notifier-prod` that can read only `database-url-app`, `telegram-bot-token` and `notifier-hmac-key`, and unwrap only with `notifier-vault-key` (`Key Vault Crypto User` scoped to that key).
3. Key `notifier-vault-key`: RSA 2048, software-protected and non-exportable, in the existing Standard vault ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 7). `web` can only read its public part (key `get`, no crypto operations).
4. Generate `notifier-hmac-key` (32 random bytes) at deploy; never print it.
5. The deploy workflow rolls the notifier with `web` and `worker`. Document `notifications_paused` and its command in [operations](../engineering/operations.md).
6. Update the cost estimate in [D15](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate) and the budget alert if needed.

## Acceptance criteria

- [ ] `what-if` shows only the new resources and role assignments.
- [ ] `unwrapKey` from `web`'s identity is refused (manual check, recorded).
- [ ] The notifier starts, reaches Postgres and Telegram, and has no ingress (manual check).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
