---
id: T115
title: Telegram link flow and notification settings
status: Blocked
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18]
depends_on: [T112, T114]
pr: ""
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

1. Tools `telegram_link`, `get_notification_settings` and `set_notification_settings`, annotated as changing GIU MCP settings only. `telegram_link` returns the risk text of P13 R2 and the link.
2. A "Notify me on Telegram" box on the sign-in consent page (unticked by default); after sign-in, a page shows the risk text and the link.
3. Link codes as in P13 R3. The copy stays pending until `/start <code>` arrives, and is deleted when the code expires.
4. In the notifier ([T117](T117-notifier-service-and-scheduler.md)): `/start <code>`, `/start`, `/stop`, `/unlink`, `/status`, `/help`. A "blocked by the user" send error counts as `/unlink`.
5. Grade categories only with grade access; turning grade access off turns them off (P13 R6).
6. Quiet hours default to 00:00–07:00 Africa/Cairo; the student can change or turn them off (Q1).
7. The notifier warns a student with Telegram linked 7 days and 1 day before their last connection expires after 90 days unused ([P13](../prd/P13-telegram-notifications.md) R34, Q2), once each, through the sent log.
8. Synthetic tests for every path; update the tool list and the website's tools reference ([T105](T105-generated-tools-reference.md)).

## Acceptance criteria

- [ ] Linking works from the tool and from the sign-in page; an expired, reused or other student's code is refused (tests).
- [ ] `/stop`, `/unlink`, the tool and a blocked bot each delete the copy (tests).
- [ ] A settings change takes effect at the next check (test).
- [ ] A new student gets 00:00–07:00 quiet hours, and can turn them off (test).
- [ ] The connection-expiry warnings go out 7 days and 1 day before, once each, and not after the student uses GIU MCP again (test with a fake clock).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Default quiet hours: none (proposed) or, for example, 00:00–07:00 Cairo time | Answered | Owner, 2026-12-22: 00:00–07:00 Africa/Cairo by default; the student can turn them off. Messages are held and delivered when quiet hours end ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22) R5). |
| Q2 | Should Telegram warn 7 days before an unused connection expires after 90 days? | Answered | Owner, 2026-12-22: yes, 7 days and 1 day before (P13 R34). |
