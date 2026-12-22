---
id: P03
title: Announcements and notifications
status: Approved
last_updated: 2026-12-19
related_tdrs: [D05, D08, D10]
---

# P03: Announcements and notifications

## Problem

The most time-sensitive information in the GIU CMS is in two places:

1. **The course announcements section**: a free-form rich-text block at the top of each course page. Instructors put quiz dates, deadlines, TA office-hours tables, evaluation slots, submission links and Calendly links there, and edit it in place.
2. **The notification feed** (`AllNotification.aspx`): a cross-course list of new content, new weeks and announcement updates.

When an instructor edits the announcements block, the feed only says "Update: Announcement". The student has to open the course and work out for themselves what changed. With six or seven courses, students miss things like a quiz that moved from Sunday to Tuesday.

## Users

All students, every week of the semester.

## User stories

1. As a student, I ask "Any announcements I should know about?" and the assistant reads the announcements of all my current courses in one call. Courses with nothing posted say "no announcements".
2. As a student, I ask "What changed in the CSEN 401 announcements?" and the assistant answers "the quiz moved from Sunday to Tuesday, and a new submission link was added on 2026-12-15", because the server kept the previous version.
3. As a student, I ask "When are the TA office hours for Digital Logic?" and the office-hours table comes through as a Markdown table that the assistant can read row by row.
4. As a student, I ask "What's new this week?" and `overview` shows new notifications **linked** to where they live: "new Lab 5 manual → Week 2026-11-30 → `contentId` 1234", plus unseen content from the home page and announcement changes with their diffs.
5. As a student, I ask "Show me all announcement notifications for Networks since Monday" and the feed is filtered by course, type and date.
6. As a student, I ask "Open that notification" and get its full title, summary and details.

## Requirements

### Course announcements

| # | Requirement |
|---|---|
| R1 | The announcements block is converted to Markdown **as-is**: headings, emphasis, links and lists kept, and **tables kept as Markdown tables**. The server doesn't try to interpret it; the AI does |
| R2 | `get_announcements(course?, season?)` returns the announcements of every current course in one call (or one course if given). Empty sections are listed as "no announcements" |
| R3 | `get_course` includes the same announcements Markdown at the top ([P02](P02-courses-and-content.md)) |
| R4 | Announcements are indexed for `search` ([P05](P05-search-and-sync.md)) |

### Change tracking (on demand)

| # | Requirement |
|---|---|
| R5 | Each time a student's request fetches a course page, the server stores the announcements version it sees for that student, if it differs from the last stored version |
| R6 | For each new version, the server records a dated, readable diff against the previous version (added, removed and changed lines; changed table cells shown per row, for example `Dr. Ahmed row: Sun 10 → Tue 12`) |
| R7 | `get_announcements` and `overview` show the diffs since the last version the student was shown |
| R8 | Tracking is **on demand only**. The server never polls the CMS in the background, because it can't log in without the student's token ([D10](../tdr/D10-on-demand-announcement-tracking.md)). A diff therefore covers all changes since that student's previous fetch, possibly several edits merged into one |
| R9 | Tracking starts the first time the student's request fetches the course. The first response says that history starts now |
| R10 | Version history is per user and kept (no TTL) until the user's data is deleted ([P08](P08-privacy-and-trust.md)) |

### Notifications

| # | Requirement |
|---|---|
| R11 | `get_notifications(course?, since?, type?, limit?, offset?)` returns feed rows: title, type (Content, Week, Announcement, ...), date, poster, course, `notificationId`. The default `limit` is 20; `offset` skips matching rows and is what the chunk footer's "Next" call sets ([T022](../tasks/T022-notifications-feed.md)) |
| R12 | `get_notification(id)` returns the full notification: title, summary (the type), flag and details. Details are cached per user for 24 hours (the cache comes with T041; [T023](../tasks/T023-notification-detail.md)) |
| R13 | The feed and the home page's unseen list are cached per user for 10 minutes |
| R14 | Reading notifications never marks anything as seen in the CMS |

### Overview and linking

| # | Requirement |
|---|---|
| R15 | `overview(days?)` (default 7 days) returns, across all current courses: recent notifications, unseen content from the home page, announcement changes with diffs, and the announcement text for upcoming deadlines. The server doesn't detect deadlines; the AI reads them from the text |
| R16 | Each notification is **linked** to its course week and item by matching course, type, title and date. A linked notification shows the week and `contentId`. An unmatched one is shown as is, never dropped |
| R17 | Long lists follow the chunking convention in [design-system](../engineering/design-system.md#chunking) |

## Non-goals

- Push notifications, email digests or alerts when the student is not asking. The product only answers when asked.
- Background polling of the CMS (see R8).

> **Note (2026-12-22):** opt-in Telegram notifications are planned in [P13](P13-telegram-notifications.md) and [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) (accepted 2026-12-22). For students who opt in, a `notifier` process will check the CMS notification feed on a schedule and stores announcement versions in the same history (R8 and the two non-goals above stay true for everyone else).
- Interpreting announcement text into structured events on the server, including deadline detection (R15).

## Acceptance criteria

- [x] A synthetic announcements fixture with a TA office-hours table comes out as a Markdown table (M2). Evidence: `tests/unit/parsers/test_announcements.py` ([T018](../tasks/T018-announcements-to-markdown.md)) and, through `get_announcements`, `tests/unit/test_announcements_tool.py` ([T021](../tasks/T021-get-announcements-tool.md)).
- [x] An edited announcements fixture (quiz day changed from Sunday to Tuesday) produces a diff that shows the change, shown by both `get_announcements` and `overview` (M5). `get_announcements`: `tests/unit/test_announcements_tool.py::test_an_edit_shows_as_a_dated_diff_once` ([T045](../tasks/T045-announcement-change-tracking.md)); `overview`: `tests/unit/test_overview_tool.py::test_an_announcement_edit_shows_as_a_diff_once` ([T048](../tasks/T048-overview-tool.md)).
- [x] The first fetch of a course says tracking starts now; it doesn't show a diff. Evidence: `tests/unit/test_announcements_tool.py::test_first_look_stores_a_baseline_and_shows_no_diff` and `test_all_courses_lead_with_a_summary_of_what_changed` ([T045](../tasks/T045-announcement-change-tracking.md)).
- [x] Two students fetching the same course have separate version histories (isolation test). Evidence: `tests/integration/test_announcement_history.py::test_users_courses_and_seasons_have_separate_histories` (Postgres) and `tests/unit/test_announcements_tool.py::test_each_student_has_their_own_history` ([T045](../tasks/T045-announcement-change-tracking.md)).
- [x] A synthetic notification "Lab 5 manual" for a course is linked to the matching week item and its `contentId`. Evidence: `tests/unit/test_notification_links.py` (`test_a_matching_notification_links_to_its_week_and_content_id`, `test_a_linked_content_notification_line`) ([T046](../tasks/T046-notification-linking.md)).
- [x] `get_notifications(type="Announcement", since=...)` filters correctly. Evidence: `tests/unit/test_notifications_tool.py` (`test_type_filter_ignores_case_and_carries_into_the_next_call`, `test_since_keeps_rows_from_that_day_on`, `test_course_filter_resolves_the_course_and_keeps_its_rows`, which combines `course` and `since`) ([T022](../tasks/T022-notifications-feed.md)).

## Open questions

None.

### Decided (2026-12-20)

| Question | Decision |
|---|---|
| Exact selectors for the home page's unseen-content list | Documented in [cms-reference](../engineering/cms-reference.md#unseen-content-homepagestnaspx): per-course `unseen / total` counts and the latest 15 unseen items, with no content IDs ([T047](../tasks/T047-unseen-content-parser.md)) |

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| How upcoming deadlines are produced in `overview` | No server-side heuristic. The server returns the announcement text and the AI interprets it (R15) |
| Cache TTL for a single notification's details | 24 hours (R12) |
| Default `limit` for `get_notifications` | 20 (R11) |
| How table changes are shown in a diff | Per row, for example `Dr. Ahmed row: Sun 10 → Tue 12` (R6) |

## Related

- TDRs: [D05](../tdr/D05-postgres-storage-and-search.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)
- Engineering: [cms-reference](../engineering/cms-reference.md), [data-model](../engineering/data-model.md#announcement-history), [design-system](../engineering/design-system.md)
- Milestones: M2 (announcements, notifications), M5 (change tracking, `overview` with linking)
