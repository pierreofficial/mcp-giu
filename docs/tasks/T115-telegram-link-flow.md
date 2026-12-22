---
id: T115
title: Telegram link flow and notification settings
status: In Review
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18]
depends_on: [T112, T114]
pr: "https://github.com/pierreofficial/mcp-giu/pull/295"
issue: 271
---

# T115: Telegram link flow and notification settings

**Related:** [P13](../prd/P13-telegram-notifications.md), [P07](../prd/P07-student-login-and-onboarding.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Engineering:** [architecture](../engineering/architecture.md), [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T112](T112-telegram-bot-setup.md), [T114](T114-notifications-key.md)

## What

A student can turn notifications on from the assistant or the sign-in page, link Telegram with a one-time code, change categories and quiet hours, and turn everything off ([P13](../prd/P13-telegram-notifications.md) R1–R8).

## Why

Opt-in linking is the only way notifications start ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 1.1).

## How

1. Tools `telegram_link`, `get_notification_settings` and `set_notification_settings`, annotated as changing GIU MCP settings only; `telegram_link` is **not** annotated read-only. `get_notification_settings` shows the linked Telegram name. `telegram_link` returns the risk text of P13 R2 and the link.
2. A "Notify me on Telegram" box on the sign-in consent page (unticked by default; ticked by default since [T132](T132-sign-in-page-redesign.md), owner decision 2026-12-23); after sign-in, a page shows the risk text and the link. Its label, risk hint, the link to the website page and the re-arm note are the `telegram_*` strings in `web/strings/en.json` (and `ar.json` until T132 made the pages English only) ([T125](T125-notifications-privacy-and-website.md)).
3. Link codes as in P13 R3. The copy stays pending until `/start <code>` arrives, and is deleted when the code expires.
4. In the notifier ([T117](T117-notifier-service-and-scheduler.md)): `/start <code>`, `/start`, `/stop`, `/unlink`, `/status`, `/help`. A "blocked by the user" send error counts as `/unlink`.
5. Grade categories only with grade access; turning grade access off turns them off (P13 R6).
6. Quiet hours default to 00:00–07:00 Africa/Cairo; the student can change or turn them off (Q1).
7. The notifier warns a student with Telegram linked 7 days and 1 day before their last connection expires after 90 days unused ([P13](../prd/P13-telegram-notifications.md) R34, Q2), once each, through the sent log.
8. Synthetic tests for every path; update the tool list and the website's tools reference ([T105](T105-generated-tools-reference.md)).
9. Link safeguards (owner decision O3: one tap on Start, [F3](../engineering/security-review-T111.md#f3-medium-planned-whoever-opens-a-link-first-gets-the-notifications)): a new code deletes the student's earlier unused codes; `/start <code>` redeems it atomically (`DELETE ... RETURNING`) in the link transaction; only private chats can link; a chat already linked to another student is refused with "/unlink first"; on a relink the old chat gets one message that notifications moved; the welcome message shows the linked Telegram name.
10. The welcome message and `/help` say "GIU Alerts never asks for your password or a code" ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)); `/help` links to the website page `/notifications/` ([T125](T125-notifications-privacy-and-website.md)).
11. The "✅ Notifications are back on" message of [T123](T123-password-expiry-estimate.md) goes to the linked chat ([F12](../engineering/security-review-T111.md#f12-low-planned-re-arming-at-sign-in-is-silent)).

## Acceptance criteria

- [x] Linking works from the tool and from the sign-in page; an expired, reused or other student's code is refused (tests).
- [x] `/stop`, `/unlink`, the tool and a blocked bot each delete the copy (tests).
- [x] A settings change takes effect at the next check (test).
- [x] A new student gets 00:00–07:00 quiet hours, and can turn them off (test).
- [x] The connection-expiry warnings go out 7 days and 1 day before, once each, and not after the student uses GIU MCP again (test with a fake clock).
- [x] The same code used twice at once links once; a new code cancels the old one; a group chat or a chat linked to another student is refused; a relink warns the old chat (tests).
- [x] The welcome message shows the Telegram name and says GIU Alerts never asks for a password or code (test).

## Implementation

Web side (`web`):

- `giu_cms_mcp.auth.telegram_link.TelegramNotifications` is the service. It is built only when `NOTIFICATIONS_ENABLED` is on, with the notifier key and the bot username; without it, the tools answer `unsupported` and the sign-in page has no box.
  - `start_link(user_id, credentials, *, fresh_sign_in)`: on `on`, a new code only (a relink); on `auth_stopped`, refused unless it comes from a fresh sign-in; otherwise it seals a copy with `seal_copy`, writes it pending with `write_pending_copy`, saves the default settings once, and adds a code (earlier codes deleted).
  - `view`, `update_settings` and `turn_off` (which deletes the copy and keeps the chat).
- Tools in `tools/telegram.py`: `telegram_link` (`SETTINGS_ONLY`), `get_notification_settings` (`READ_ONLY_LOCAL`) and `set_notification_settings` (`SETTINGS_ONLY_REPEATABLE`). Unlinking is only in the bot. The Telegram name is escaped as untrusted text.
- The sign-in page box and the page after it are described in [design-system](../engineering/design-system.md#login-and-consent-page).
- Migration `0021` adds `telegram_links.display_name` ([data-model](../engineering/data-model.md#telegram_links)).

Notifier side, library code only: `giu_cms_mcp.notify.bot`, `notify.messages` and `notify.expiry`, all tested against Postgres. No process, loop or Telegram client is part of T115.

### What T117 must wire

1. For each Telegram `message` update: `BotCommands(engine, site_url=...).handle(BotUpdate(chat_id, chat.type, text, display_name), now)`, where `display_name` is the sender's first and last name. Send each returned `Outgoing` as **plain text** (no `parse_mode`), after `handle` returns.
2. When a send fails with 403 "bot was blocked by the user": `BotCommands.chat_blocked(chat_id)`, which unlinks the chat and deletes the copy, like `/unlink`.
3. In the scheduler: `due_expiry_warnings(engine, hasher, now)`; send each `DueWarning.text` to its `chat_id`, then `record_sent` with its `event_key`, so each warning goes out once.
4. The "back on" message `notify.messages.BACK_ON` for [T123](T123-password-expiry-estimate.md) re-arming.

Items 1 to 3 are wired in `notify/service.py` ([T117](T117-notifier-service-and-scheduler.md)); item 4 is sent by `notify/back_on.py` since T123.

## Blockers

Waits for [T112](T112-telegram-bot-setup.md) and [T114](T114-notifications-key.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Default quiet hours: none (proposed) or, for example, 00:00–07:00 Cairo time | Answered | Owner, 2026-12-22: 00:00–07:00 Africa/Cairo by default; the student can turn them off. Messages are held and delivered when quiet hours end ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22) R5). |
| Q2 | Should Telegram warn 7 days before an unused connection expires after 90 days? | Answered | Owner, 2026-12-22: yes, 7 days and 1 day before (P13 R34). |
| Q3 | Where is the linked Telegram name stored? | Answered | Coordinator, 2026-12-22: a new `telegram_links.display_name` column in migration `0021` (0020 is T116's; whichever PR merges second fixes the chain). At most 64 characters, control characters removed. It is untrusted text: escaped in tool output, and Telegram messages are sent as plain text. |
| Q4 | Which categories can the tools set? | Answered | Coordinator, 2026-12-22: the P13 categories as stored by T113 (`Category`, labelled by `CATEGORY_LABELS`), with their labels; grade categories need grade access. |
| Q5 | What does `telegram_link` do in each state? | Answered | Coordinator, 2026-12-22: `on` gives only a new code (a relink); `auth_stopped` is refused (sign in again); otherwise it seals the copy, writes it pending and adds a code. |
| Q6 | What happens to grade categories when grade access goes off? | Answered | Coordinator, 2026-12-22: they are removed from the settings and the schedule. Default categories apply only when the settings are first created. |
| Q7 | Which tools, and is there an unlink tool? | Answered | Coordinator, 2026-12-22: three tools, always registered; unlinking is only in the bot; settings can be changed before linking. |
| Q8 | The website and docs say GIU MCP is "read-only". | Answered | Coordinator, 2026-12-22: keep the promise accurate as "never changes anything in your CMS or portal account"; the new tools change only GIU MCP's notification settings. The tools reference marks the Telegram tools "coming soon" while `NOTIFICATIONS_LIVE` is false. |
| Q9 | `/start <code>` from a chat linked to another student: is there a reply? | Answered | Coordinator, 2026-12-22: yes, the "/unlink first" message, even though the transaction rolls back and the code is kept. |
| Q10 | When is the service built? | Answered | Coordinator, 2026-12-22: only when the notifier key and the bot username are both set; otherwise linking is unavailable, with a clear message. |
