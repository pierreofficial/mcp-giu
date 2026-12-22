---
id: T112
title: Telegram bot setup
status: Blocked
milestone: M14
related_prds: [P13]
related_decisions: [D18]
depends_on: [T111]
pr: ""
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
2. Turn group joining off (`/setjoingroups`): the bot works only in private chats.
3. Store the token as the Key Vault secret `telegram-bot-token`, readable only by the notifier identity ([T124](T124-notifier-infrastructure.md)). Never in the repository, `.env.example` or logs.
4. Add `TELEGRAM_BOT_USERNAME` to the settings `web` reads (not secret), and read the token into a `Secret` type so it can't be printed.
5. Record the bot's username and the rotation steps (BotFather `/revoke`, update the secret, restart the notifier) in [operations](../engineering/operations.md).

## Acceptance criteria

- [ ] `getMe` with the stored token returns the expected username (manual check, recorded).
- [ ] The token is only in Key Vault; a secret scan of the repository finds nothing.
- [ ] The rotation steps are in operations.md.

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Bot display name and username | Answered | Owner, 2026-12-22: display name "GIU Alerts", username `@mcpuni_bot`. The username is generic so the same bot can serve other universities later. The owner created the bot in BotFather on 2026-12-22. |
