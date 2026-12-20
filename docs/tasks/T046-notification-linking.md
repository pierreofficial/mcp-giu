---
id: T046
title: Link notifications to course items
status: In Progress
milestone: M5
related_prds: [P03]
related_decisions: []
depends_on: [T022, T017, T041]
pr: ""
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

- [ ] A matching notification is linked to its week and `contentId` (test).
- [ ] A notification with no match stays unlinked (test).

## Blockers

None.

## Open questions

None.
