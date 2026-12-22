---
id: T124
title: Notifier infrastructure
status: In Review
milestone: M14
related_prds: [P13]
related_decisions: [D18, D15]
depends_on: [T111]
pr: "https://github.com/pierreofficial/mcp-giu/pull/287"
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
2. User-assigned identity `id-unimcp-notifier-prod` that can read only `database-url-notifier` (the role `unimcp_notifier` of [T113](T113-notifications-data-model.md), owner decision O4), `telegram-bot-token` and `notifier-hmac-key`, and unwrap only with `notifier-vault-key` (`Key Vault Crypto User` scoped to that key).
3. Key `notifier-vault-key`: RSA 2048, software-protected and non-exportable, in the existing Standard vault ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 7). `web` gets **no** role on the key: its public part (PEM) and version are deployed to `web` as non-secret settings ([T114](T114-notifications-key.md), [F8](../engineering/security-review-T111.md#f8-low-planned-webs-permission-to-read-the-public-key-isnt-pinned-down)). The key stays in the current vault (owner decision O5; revisit if the notifier ever gets ingress).
4. Generate `notifier-hmac-key` (32 random bytes) at deploy; never print it.
5. The deploy workflow rolls the notifier with `web` and `worker`. Document `notifications_paused` and its command in [operations](../engineering/operations.md).
6. Update the cost estimate in [D15](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate) and the budget alert if needed.
7. Add `database-url-notifier` and the role's password secret (read only by `migrate`, which sets it); `migrate` creates `unimcp_notifier` ([T113](T113-notifications-data-model.md)).
8. The notifier container gets no other secret or environment variable: no `hmac-key`, no app or admin database URL, no `GIU_*` ([F1](../engineering/security-review-T111.md#f1-high-accepted-o1-a-compromised-notifier-can-log-in-as-every-opted-in-student)).
9. A check in CI or the deploy fails if any identity other than the notifier has a data action that includes `unwrapKey` or `decrypt` on `notifier-vault-key` ([F8](../engineering/security-review-T111.md#f8-low-planned-webs-permission-to-read-the-public-key-isnt-pinned-down)).

## Acceptance criteria

- [ ] `what-if` shows only the new resources and role assignments.
- [ ] `unwrapKey` from `web`'s identity is refused (manual check, recorded).
- [ ] The notifier starts, reaches Postgres and Telegram, and has no ingress (manual check).
- [ ] `web`'s identity has no role on `notifier-vault-key`, and the deploy check fails on a test role assignment (recorded).
- [ ] The notifier's template references only `database-url-notifier`, `telegram-bot-token` and `notifier-hmac-key` (review of `what-if`).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Name of the Key Vault secret with `unimcp_notifier`'s password, and the variable `migrate` reads it from | Answered | [T113](T113-notifications-data-model.md) (#290): the secret `notifier-db-password`, read by `migrate` as `NOTIFIER_DB_PASSWORD` (`store/notifier_role.py`; `NOTIFIER_DB_ROLE` is optional and defaults to `unimcp_notifier`, the user in `database-url-notifier`). `migrate` skips the notifier role while the variable is unset, so `notifierSecretsReady` can stay off |
| Q2 | How to deploy the notifier before `mcp-giu notifier` exists ([T117](T117-notifier-service-and-scheduler.md)) | Answered | Two Bicep switches, both off: `notifierSecretsReady` (after T113 and the bot token) and `deployNotifier` (after T117). The identity, key and key role are created now ([infra/README](../../infra/README.md#notifier)) |
