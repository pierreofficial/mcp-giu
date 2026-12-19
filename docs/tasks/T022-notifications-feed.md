---
id: T022
title: Notifications feed and get_notifications
status: Ready
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T014, T015, T019]
pr: ""
issue: 23
---

# T022: Notifications feed and get_notifications

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: notification feed allnotificationaspx](../engineering/cms-reference.md#notification-feed-allnotificationaspx), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T014](T014-error-page-detection.md), [T015](T015-tool-output-helpers.md), [T019](T019-course-argument-resolution.md)

## What

Parse `AllNotification.aspx` and add `get_notifications(course?, since?, type?, limit?)`: title, type, date, poster, course, notificationId; chunked.

## Why

The feed is the cross-course "what's new" list ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Write the parser (columns in [cms-reference](../engineering/cms-reference.md#notification-feed-allnotificationaspx)).
2. Filter by course, since and type; apply `limit` with a default of 20 (Q1); chunk with a next pointer.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] Feed rows parse from fixtures.
- [ ] Each filter works (tests).
- [ ] Without `limit`, 20 rows are returned (test).
- [ ] Long feeds are chunked with a correct next pointer.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the default `limit` (rows per call) for `get_notifications`? | Answered | 20. (2026-12-19) |
