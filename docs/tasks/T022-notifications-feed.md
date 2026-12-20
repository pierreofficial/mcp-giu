---
id: T022
title: Notifications feed and get_notifications
status: Done
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T014, T015, T019]
pr: "https://github.com/pierreofficial/mcp-giu/pull/126"
issue: 23
---

# T022: Notifications feed and get_notifications

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: notification feed allnotificationaspx](../engineering/cms-reference.md#notification-feed-allnotificationaspx), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T014](T014-error-page-detection.md), [T015](T015-tool-output-helpers.md), [T019](T019-course-argument-resolution.md)

## What

Parse `AllNotification.aspx` and add `get_notifications(course?, since?, type?, limit?, offset?)`: title, type, date, poster, course, notificationId; chunked.

## Why

The feed is the cross-course "what's new" list ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Write the parser (columns in [cms-reference](../engineering/cms-reference.md#notification-feed-allnotificationaspx)).
2. Filter by course, since and type; apply `limit` with a default of 20 (Q1); chunk with a next pointer.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] Feed rows parse from fixtures. Evidence: `tests/unit/parsers/test_notifications.py` parses the synthetic `notifications/normal` (25 rows, newest first), `empty` (header only, `[]`), `edge` (Arabic, Markdown characters, 12 AM and 12 PM, two seasons) and `layout_changed` fixtures, plus the CMS error page (`NotFound`) and 9 structure breaks (`LayoutChanged`). Each row has its notificationId, title, type, details, date, poster, course code, name, courseId and seasonId. The column layout was checked against the live page, read-only (counts only), on 2026-12-20.
- [x] Each filter works (tests). Evidence: `tests/unit/test_notifications_tool.py`: `test_course_filter_resolves_the_course_and_keeps_its_rows` (`course` with `since`, resolved like `get_course`), `test_since_keeps_rows_from_that_day_on`, `test_type_filter_ignores_case_and_carries_into_the_next_call`, `test_filters_matching_nothing_describe_the_feed`, `test_ambiguous_course_lists_the_matches_without_reading_the_feed`, `test_unknown_course_is_not_found` and `test_invalid_arguments_fail_without_a_request`.
- [x] Without `limit`, 20 rows are returned (test). Evidence: `test_shows_the_newest_20_rows_and_the_next_call` gets the 20 newest of 25 rows from one feed request.
- [x] Long feeds are chunked with a correct next pointer. Evidence: the default chunk ends ``Showing notifications 1–20 of 25. Next: `get_notifications(offset=20)` ``, and that call returns rows 21–25 ending `End of notifications.` (`test_next_call_returns_the_last_chunk`). `test_limit_chunks_and_carries_into_the_next_call`, `test_course_filter_resolves_the_course_and_keeps_its_rows` and `test_type_filter_ignores_case_and_carries_into_the_next_call` check that the "Next" call keeps `limit` and the filters, `test_one_row_chunk_names_the_notification` checks a one-row chunk, and `test_offset_past_the_end_is_not_found` checks an offset past the end.

## Decisions

- **`offset` argument.** Added as the next pointer (rows to skip among the matching rows, default 0). The footer's "Next" call repeats the filters, gives `course` as its resolved courseId, and leaves out `limit` when it is 20.
- **`course` resolution.** Resolved with `resolve_course` like every `course` argument ([design-system](../engineering/design-system.md#course-arguments)), so it costs one all-courses request, before the feed request. Rows are kept by courseId.
- **`since`** is a date, `YYYY-MM-DD`, inclusive. **`type`** matches the CMS type case-insensitively. Invalid arguments fail with `not_found` before any request.
- **Filters matching nothing** aren't an error: the reply gives the feed's size, date range and types. An empty feed says "No notifications in your feed."
- **Date and time** are shown as the CMS gives them (`YYYY-MM-DD HH:MM`, CMS local time). The Details column is parsed but not shown.
- The per-user cache and `refresh` come with [T041](T041-per-user-cache.md).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the default `limit` (rows per call) for `get_notifications`? | Answered | 20. (2026-12-19) |
