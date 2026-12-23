---
id: T136
title: Show grades in Telegram with /grades on
status: Done
milestone: M14
related_prds: [P13, P08, P12]
related_decisions: [D18]
depends_on: [T121]
pr: 340
issue: 339
---

# T136: Show grades in Telegram with /grades on

**Related:** [P13](../prd/P13-telegram-notifications.md) R16, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.3, [P08](../prd/P08-privacy-and-trust.md)  
**Engineering:** [data-model: notification_settings](../engineering/data-model.md#notification_settings), [security: S17](../engineering/security.md)  
**Depends on:** [T121](T121-grade-notifications.md)

## What

A student can choose, from the bot, to see their new grades in GIU Alerts itself. `/grades on` makes new midterm and course grade messages carry the grade, hidden as a Telegram spoiler until tapped; `/grades off` (the default) keeps today's "a grade is out", which now ends with a short tip suggesting `/grades on`.

## Why

The owner asked for it on 2026-12-23: students want the grade right away in Telegram, without asking their AI app. It reverses part of P13 R16 and D18 ("no grade value is ever sent"), for students who turn it on only. Owner decisions: per student, off by default; plain-text `/grades on` and `/grades off`; no warning when turning it on, and a suggestion in the grade messages while it is off; midterms and course grades only, the transcript unchanged.

## How

1. A boolean `notification_settings.show_grade_values`, not null, default false (migration `0023`), and `NotificationSettings.show_grade_values`. `drop_grade_categories` (grade access turned off) sets it back to false.
2. The bot ([`notify/bot.py`](../../src/giu_cms_mcp/notify/bot.py)): `/grades on` and `/grades off`. On needs grade access (`users.grade_access_at`, as for the grade categories); without it the bot says how to give it. `/grades` alone, or anything else after it, explains the two. The log line `telegram_grade_values_changed` carries only `on`. `/status` (with grade access and a grade category on) and the welcome say which one is on; `/help` and the unknown-command reply list `/grades`. No warning when turning it on (owner).
3. The checks ([`notify/grade_checks.py`](../../src/giu_cms_mcp/notify/grade_checks.py)) put the value on the item, never in a template slot: a midterm's percentage ("85%") and a course grade row's grade ("8/10"). `Item.value` and `News.value` are hidden from `repr`, and the value is never part of a log, a stored row or an exception. The fingerprints are unchanged (they already covered the value).
4. Messages ([`notify/messages.py`](../../src/giu_cms_mcp/notify/messages.py)): the slot guard (`FORBIDDEN_SLOT_WORDS`) stays for every template. A separate path, `GRADE_VALUE_CATEGORIES` (midterms and course grades only), adds the value after the rendered message: `with_grade_value` gives "📝 CSEN 401: new grade: Quiz 2: 8/10" with a spoiler entity over "8/10". With the setting off, `with_grade_hint` adds "💡 Send /grades on to see your grades right here." on its own line, on every grade message (short, so not limited to some messages).
5. More than 5 grades at once (P13 R19): with the setting on, one message "📝 6 new grades:" with a line per grade ("• CSEN 401: new grade: Quiz 2: 8/10"), each value a spoiler; lines that don't fit Telegram's length end with "…and N more. Ask your AI app for all your grades." With it off, the usual "📢 N new items in …" summary plus the tip. The catch-up summary after a re-arm stays names only, without values or tip.
6. Telegram ([`notify/telegram.py`](../../src/giu_cms_mcp/notify/telegram.py)): `send_message` takes `entities` (type, offset, length in UTF-16 code units) and still sends no `parse_mode`. `OutgoingMessage` carries them through the send queue; its text and entities are hidden from `repr`.
7. The round ([`notify/round.py`](../../src/giu_cms_mcp/notify/round.py)) shows values only when the student turned it on **and** still has grade access. Grades that came out before turning it on are not sent (they are already fingerprinted), and there is no "from X to Y" (old values are not stored).
8. Docs: P13 R16, D18 decision 4.3, T121, the security and data-model docs. Website: the notifications page (new section "See your grades right in Telegram"), the notifications data and Telegram demo, the FAQ, the landing page and the privacy page.

## Acceptance criteria

- [x] With `/grades` off, no grade value reaches any message and each grade message ends with the tip; with it on, the value reaches only the message text, inside a spoiler; in both cases no value reaches any log record or stored row (tests): `tests/integration/test_notifier_grade_rounds.py` (`test_distinctive_values_reach_no_log_and_only_an_opted_in_message[off]` and `[on]`, with 17.25, 93% and a GPA of 1.37 through every grade check, a 6-item summary, a re-arm catch-up and a failing check; every log record and every row of the notification tables and `users`).
- [x] Values show only with grade access, and stop when it is turned off (test): `test_grade_values_wait_for_grade_access_and_stop_with_it`.
- [x] `/grades on`, `/grades off`, `/grades` alone, an unlinked chat and a student without grade access each get the right reply, and `/status` and `/help` show it (tests): `tests/integration/test_telegram_bot.py` (`test_grades_on_and_off_switch_grade_values_in_the_messages`, `test_grades_without_on_or_off_explains_it`, `test_grades_on_needs_grade_access_and_a_linked_chat`, `test_turning_grade_access_off_turns_grade_values_off`, `test_help_lists_grades`).
- [x] The slot guard still refuses a template slot that could carry a grade (`test_a_template_slot_that_could_carry_a_grade_is_refused`); spoiler offsets count an emoji as two UTF-16 units (`tests/unit/test_notifier_messages_round.py`, `tests/unit/test_notifier_telegram.py`).
- [x] The migration adds the column with default false and downgrades cleanly; settings default to off and round-trip (tests): `tests/integration/test_migrations.py` (`test_the_grade_values_migration_downgrades_and_upgrades_cleanly`), `tests/integration/test_notifications_store.py`.
- [x] The website says a grade message only says a grade is out unless the student sends `/grades on`; `npm run check`, `npm run build` and `npm run check:links` pass.

## Notes

- **Owner step after deploy:** add `grades - See your grades in the messages (on/off)` to the bot's commands in BotFather ([T112](T112-telegram-bot-setup.md)), so `/grades` shows in Telegram's command menu.
- Telegram, the company, can read message text, so with `/grades on` it can see those grades; the privacy page says so in "What Telegram sees".

## Blockers

None.

## Open questions

None.
