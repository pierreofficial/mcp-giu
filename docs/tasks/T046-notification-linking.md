---
id: T046
title: Link notifications to course items
status: In Review
milestone: M5
related_prds: [P03]
related_decisions: []
depends_on: [T022, T017, T041]
pr: "https://github.com/pierreofficial/mcp-giu/pull/161"
issue: 47
---

# T046: Link notifications to course items

**Related:** [P03](../prd/P03-announcements-notifications.md)  
**Engineering:** [data-model: file_access](../engineering/data-model.md#file_access)  
**Depends on:** [T022](T022-notifications-feed.md), [T017](T017-course-page-parser.md), [T041](T041-per-user-cache.md)

## What

Match each notification (course + type + title + date) to its course week and item, so it shows as "new Lab 5 manual → Week 2026-11-30 → `contentId` 1234".

## Why

Bare notification titles are hard to act on ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Match on course, item type and title against the parsed course page.
2. Unmatched notifications are shown unlinked, never guessed.
3. Tests with synthetic feed and course fixtures, including no match and several candidates.

## Acceptance criteria

- [x] A matching notification is linked to its week and `contentId` (test). Evidence: `tests/unit/test_notification_links.py` (`test_a_matching_notification_links_to_its_week_and_content_id`, `test_a_week_notification_links_to_the_week_in_its_details`, and `test_links_the_feed_reading_each_course_page_once`, which links the synthetic feed against a served course page).
- [x] A notification with no match stays unlinked (test). Evidence: `tests/unit/test_notification_links.py` (`test_a_notification_with_no_match_stays_unlinked`, `test_several_candidates_leave_the_notification_unlinked`, `test_another_course_or_season_is_never_matched`, `test_a_week_notification_without_its_week_stays_unlinked`, `test_an_announcement_is_never_linked`).

The matcher, the course-page reader and the line formatter live in `src/giu_cms_mcp/tools/notification_links.py`. `get_notifications` is unchanged: the linked lines are shown by `overview` ([T048](T048-overview-tool.md)), which also reuses `link_title` for the home page's unseen items.

## Blockers

None.

## Open questions

None.
