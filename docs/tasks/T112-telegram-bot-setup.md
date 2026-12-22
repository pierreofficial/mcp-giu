---
id: T112
title: Telegram bot setup
status: In Progress
milestone: M14
related_prds: [P13]
related_decisions: [D18]
depends_on: [T111]
pr: "https://github.com/pierreofficial/mcp-giu/pull/287"
issue: 268
---

# T112: Telegram bot setup

**Related:** [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Engineering:** [operations: Azure resources](../engineering/operations.md#azure-resources), [D15: secrets](../tdr/D15-azure-container-apps-hosting.md#secrets)  
**Depends on:** [T111](T111-d18-security-review.md)

## What

The GIU Alerts Telegram bot (`@mcpuni_bot`) exists, its token is in Key Vault as `telegram-bot-token`, and its username is a `web` setting (`TELEGRAM_BOT_USERNAME`).

## Why

Every message and every link goes through the bot ([P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 3.2).

## How

1. The owner creates the bot in BotFather with the name and username decided in Q1, sets its description to "Notifications for your GIU grades, attendance, exam seats, and new course content.", its about text and picture, and sets the commands `/start`, `/stop`, `/unlink`, `/status` and `/help`.
2. Turn group joining off (`/setjoingroups`): the bot works only in private chats. Leave privacy mode on (`/setprivacy`, the default) ([F3](../engineering/security-review-T111.md#f3-medium-planned-whoever-opens-a-link-first-gets-the-notifications)).
3. Store the token as the Key Vault secret `telegram-bot-token`, readable only by the notifier identity ([T124](T124-notifier-infrastructure.md)). Never in the repository, `.env.example` or logs.
4. Add `TELEGRAM_BOT_USERNAME` to the settings `web` reads (not secret), and read the token into a `Secret` type so it can't be printed.
5. Record the bot's username and the rotation steps (BotFather `/revoke`, update the secret, restart the notifier) in [operations](../engineering/operations.md).
6. Never set a webhook on the bot: the notifier uses long polling and checks this hourly ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging), [T117](T117-notifier-service-and-scheduler.md)). The steps to revoke a leaked token go in the runbook of [T126](T126-notifications-monitoring-and-alerts.md).

## Acceptance criteria

- [x] `getMe` with the stored token returns the expected username (manual check, recorded). _Evidence:_ 2026-12-22, with the token in `kv-unimcp-prod-kdjza`: `getMe` returns `mcpuni_bot`. The earlier token was revoked and now returns 401.
- [x] The token is only in Key Vault; a secret scan of the repository finds nothing. _Evidence:_ 2026-12-22, a search of every commit on every branch for the bot token format (`<digits>:<35 characters>`) finds nothing; the token is read only from the `telegram-bot-token` secret ([PR #287](https://github.com/pierreofficial/mcp-giu/pull/287)).
- [x] The rotation steps are in operations.md. _Evidence:_ [operations: rotating the bot token](../engineering/operations.md#rotating-the-bot-token).
- [ ] Group joining is off and privacy mode is on; `getWebhookInfo` shows no webhook (manual check, recorded). _Done so far:_ 2026-12-22, `getWebhookInfo` shows an empty `url`; the description, short description and commands are set through the Bot API. _Left for the owner in BotFather:_ `/setjoingroups` → Disable and `/setuserpic`, then record that privacy mode is on.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Bot display name and username | Answered | Owner, 2026-12-22: display name "GIU Alerts", username `@mcpuni_bot`. The username is generic so the same bot can serve other universities later. The owner created the bot in BotFather on 2026-12-22. |
