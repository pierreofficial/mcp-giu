---
id: T048
title: overview tool
status: In Review
milestone: M5
related_prds: [P03]
related_decisions: [D10]
depends_on: [T045, T046, T047]
pr: "https://github.com/pierreofficial/mcp-giu/pull/166"
issue: 49
---

# T048: overview tool

**Related:** [P03](../prd/P03-announcements-notifications.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [design-system: mcp tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T045](T045-announcement-change-tracking.md), [T046](T046-notification-linking.md), [T047](T047-unseen-content-parser.md)

## What

Add `overview(days?)` (default 7): linked notifications, unseen content, announcement changes with diffs, and the announcement text the AI reads for upcoming deadlines.

## Why

This is the "what's new this week?" answer in one call ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Combine the outputs of [T046](T046-notification-linking.md), [T047](T047-unseen-content-parser.md) and [T045](T045-announcement-change-tracking.md) for the period.
2. Deadlines: no server-side date heuristic. Return the announcement text for the period and let the AI interpret it (Q1).
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] Each of the four parts appears with fixtures (test). Evidence: `tests/unit/test_overview_tool.py::test_returns_the_four_parts_in_one_call` (all four parts in order, one request per page) and, part by part, `test_notifications_link_to_the_course_pages_already_read`, `test_an_unseen_item_in_the_home_list_gets_its_date_and_teacher`, `test_an_announcement_edit_shows_as_a_diff_once` and `test_announcements_are_returned_as_staff_wrote_them`.
- [x] `days` limits the period (test). Evidence: `test_days_defaults_to_a_week_and_limits_each_part` (7 days: notifications, unseen items and week announcements), `test_one_day`, `test_days_out_of_range_is_rejected_without_a_request` and `test_more_notifications_than_shown_point_to_get_notifications`.
- [x] The server does no date parsing for deadlines; announcement text is returned as is (test). Evidence: `test_announcements_are_returned_as_staff_wrote_them` (the quiz date and the office-hours table come through unchanged, with nothing added).

## Decisions

- **One module, `tools/overview.py`.** The tool reads, one after another: the all-courses page (read again when the cached copy has no current season), each active current course's page, the notifications feed and the home page's unseen content. All reads go through the per-user cache (T041); the home page uses `UNSEEN_TTL`. That is one request per course plus three when nothing is cached. The result shows the oldest cached age, and `refresh: true` reads everything again.
- **The period** is the last `days` days up to today's date in UTC. `days` is a whole number from 1 to 365 (default 7); anything else is `not_found`, with no request made. CMS dates have no time zone, so a row is in the period when its date is on or after the first day, and nothing later is dropped. A week is in the period when any of its seven days is.
- **Notifications**: the period's rows, newest first, at most 30, linked with `link_notification` against the course pages already read. Only a notification for a course outside the current season's pages goes through `link_notifications`, which may read that page. When there are more than 30, a line points to `get_notifications(since=…, offset=30)`, which uses the same `since` filter.
- **Unseen content** follows [T047](T047-unseen-content-parser.md). Per course it shows the home page's "X of Y unseen", the course page's `data-seen="no"` items in the period's weeks (with week and `contentId`), and the home page's latest unseen items posted in the period. An item matching a latest item by course ID and title (without the `n - ` prefix) gets that item's date and teacher (`first.last`) and counts as in the period when it was posted in it, even in an earlier week. Unseen items of earlier weeks are counted, with a `get_course(...)` call. Courses with unseen content that aren't read (another season) are listed from the home page alone.
- **Announcement changes** are not limited by `days`: they are everything since the student last looked, as in `get_announcements`, and showing them marks them seen (D10). The part reuses `changes_summary`, `course_heading` and `changes_since_last_looked` from `tools/announcements.py`.
- **Announcements**: each course's announcements block as is (`announcements_markdown`), then `**Week YYYY-MM-DD announcement:** …` for the period's weeks. No date parsing and no deadline heuristic (Q1).
- **Failures**: a course page, the feed or the home page that can't be read shows its error in its place, and the rest is returned (as in T046). A rejected password or connection fails the call, as does every read failing. `notifications.cached_notifications(user)` is the cached feed read with raw errors, for this; `read_notifications` wraps it in `cms_errors` as before.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are "upcoming deadlines mentioned in announcements" produced: a server-side date heuristic, or the relevant announcement text for the AI to read? ([P03](../prd/P03-announcements-notifications.md#open-questions)) | Answered | No server-side heuristic. The server returns the announcement text and the AI interprets it. (2026-12-19) |
