---
id: T141
title: Clearer Telegram messages
status: In Review
milestone: M14
related_prds: [P13]
related_decisions: [D18]
depends_on: [T136]
pr: 342
issue: 341
---

# T141: Clearer Telegram messages

**Related:** [P13](../prd/P13-telegram-notifications.md) R9-R16, R19, R20, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4  
**Engineering:** [cms-reference: course grades](../engineering/cms-reference.md)  
**Depends on:** [T136](T136-grade-values-in-telegram.md)

## What

GIU Alerts no longer announces a grade that isn't out, names the course in every message as "Machine Learning (ICS504)", and lays each message out with one fact per line.

## Why

The owner reported it on 2026-12-23 and approved the new texts. A read-only look at the live portal showed the causes:

1. An item that isn't graded yet shows the maximum alone (`/ 40`). Only an empty cell was skipped, so `/ 40` was announced as a new grade.
2. The portal's course label starts with the faculty (`GIU-Cairo.<faculty> - <program> - ICS501 Software Project I`), and the message showed that part.
3. Only the element was named ("Question1"), not the quiz it belongs to. The quiz is filled only on the first row of its group.
4. Content, announcement and attendance messages showed only the course code.

## How

1. **Blank grades** ([`notify/grade_checks.py`](../../src/giu_cms_mcp/notify/grade_checks.py), `is_grade`): with a slash, a number must come before it, so `/ 40` is skipped and `0 / 20` is sent. Without a slash, a number or a letter grade counts.
2. **Names**: `course_name` takes the label part that starts with a course code (`ICS501`, `CSEN 401`) and falls back to the last part. `item_name` joins the quiz, carried down its group, and the element ("Quiz 3, Question 1"), and drops parts that repeat or say nothing ("Total Grade"). Both still cut anything shaped like a grade.
3. **Nothing is sent again**: `Item.key`, `Item.seen` and the CMS feed ids are unchanged, so what students already have stored still matches. The new names are for display only. A row stored as `/ 40` sends one message when its grade comes out.
4. **Messages** ([`notify/messages.py`](../../src/giu_cms_mcp/notify/messages.py)): the new layouts, `course_title` for "Name (CODE)", and one list layout (`_course_list`) for more than 5 items, more than 5 grades and the catch-up after a stop. `Item.label` and `News.label` are an item's short text in a list. A list drops whole lines to stay within 1000 characters, so it never cuts a spoiler, and ends with how many are left.
5. **Grade privacy is unchanged** (P13 R16): values are added outside the template slots, as spoilers, only with `/grades on`. The two mixed lists never carry one.
6. Docs: P13, the CMS reference (the live page shapes). Website: the notifications page, its message data and the landing page bubble.

No migration, setting or new Azure resource.

## Acceptance criteria

- [x] `/ 40` sends nothing, `/ 40` then `35 / 40` sends one message, `0 / 20` is sent: `tests/integration/test_notifier_grade_rounds.py` (`test_an_ungraded_row_sends_nothing_until_it_is_graded`), `tests/unit/test_notifier_grade_checks.py` (`test_only_a_number_before_the_slash_is_a_grade`).
- [x] Nothing already seen is sent again after the deploy, with the stored rows written as the old code wrote them: `test_what_was_stored_before_t141_is_not_sent_again`.
- [x] The portal's label gives "Software Project I (ICS501)" and rows after a group's first name the right quiz: `test_course_name_is_the_course_part_of_the_label`, `test_item_name`, `test_an_ungraded_row_sends_nothing_until_it_is_graded` (its second row has no quiz name).
- [x] Each approved text is what is sent: `tests/unit/test_notifier_cms_feed.py`, `test_notifier_announcement_changes.py`, `test_notifier_attendance_and_seat_messages.py`, `test_notifier_messages_round.py`.
- [x] The lists have the right spoiler offsets (UTF-16) and stay within 1000 characters without cutting a line: `test_a_grades_summary_lists_each_course_and_hides_each_value`, `test_a_long_grades_summary_never_cuts_a_line`, `test_a_long_summary_counts_what_does_not_fit`.
- [x] No grade value without `/grades on`, in a mixed list or in a log: `test_distinctive_values_reach_no_log_and_only_an_opted_in_message`, `test_the_rearm_summary_mixes_categories_and_never_shows_a_grade`.
- [x] The website shows the new messages; `npm run check`, `npm run build` and `npm run check:links` pass.

## Notes

- `get_course_grades` still returns `/ 40` for an item that isn't graded yet, as the portal shows it. Left as is; the notifier alone skips those rows.

## Blockers

None.

## Open questions

None.
