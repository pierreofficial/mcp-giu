---
id: T123
title: Password expiry estimate, warnings and AI reply note (level 2)
status: Blocked
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18]
depends_on: [T122, T115]
pr: ""
issue: 279
---

# T123: Password expiry estimate, warnings and AI reply note (level 2)

**Related:** [P13](../prd/P13-telegram-notifications.md), [P07](../prd/P07-student-login-and-onboarding.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T122](T122-password-stopped-alert.md), [T115](T115-telegram-link-flow.md)

## What

After a student signs in again following a 401, the server estimates when the password expires next, warns on Telegram 7, 3 and 1 days before, adds a short note to AI tool replies in the last days, and re-arms notifications ([P13](../prd/P13-telegram-notifications.md) R24–R28).

## Why

Students can only change the password from a university PC, so a few days' warning saves them from losing GIU MCP when they need it.

## How

1. On a successful sign-in with `users.cms_auth_failed_at` or `users.portal_auth_failed_at` set: set `users.password_changed_at` to the last successful login before the 401 (Q1), clear both flags, and, if Telegram is still linked, write a new copy ([T114](T114-notifications-key.md)) and send "✅ Notifications are back on." to the linked chat. Re-arm only from `auth_stopped`, never from `off`.
2. Config settings `password_cycle_days` (default 30, Q2) and `password_note_days` (3).
3. The notifier sends the 7, 3 and 1 day warnings once each per estimate, through the sent log.
4. `web` adds the note of P13 R27 to tool replies, at most once an hour per connection (Q3), for every student with an estimate in the window.
5. No estimate, warning or note before the first observed change, or when the estimate is stale (P13 R28).
6. Whenever a sign-in would re-arm notifications, the consent page says "Telegram notifications will turn back on" with a box, ticked, that the student can untick ([F12](../engineering/security-review-T111.md#f12-low-planned-re-arming-at-sign-in-is-silent)).

## Acceptance criteria

- [ ] A sign-in after a 401 records the estimate and re-arms notifications without relinking (test).
- [ ] Warnings go out at 7, 3 and 1 days, once each (test with a fake clock).
- [ ] The note appears only in the window and at the agreed frequency (test).
- [ ] The consent page shows the re-arm line only when a re-arm would happen, and unticking it leaves notifications stopped; a student who turned notifications `off` is never re-armed (tests).

## Blockers

Waits for [T122](T122-password-stopped-alert.md) and [T115](T115-telegram-link-flow.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Estimate from the last successful login before the 401 (never late, proposed) or from the 401 time | Answered | Coordinator, 2026-12-22: the last successful login before the 401, so warnings are never late ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22)). |
| Q2 | Default cycle: 30 days, the same for every student? | Answered | Coordinator, 2026-12-22: a config setting, default 30. |
| Q3 | Note frequency: at most once an hour per connection (proposed), once a day, or on every reply | Answered | Coordinator, 2026-12-22: at most once an hour per connection. |
