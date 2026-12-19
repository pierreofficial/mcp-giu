---
id: T041
title: Per-user cache with TTLs
status: Ready
milestone: M5
related_prds: [P02, P03, P06]
related_decisions: [D05]
depends_on: [T004, T020, T021, T022, T023, T026]
pr: ""
issue: 42
---

# T041: Per-user cache with TTLs

**Related:** [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md), [P06](../prd/P06-group-chat.md), [D05](../tdr/D05-postgres-storage-and-search.md)  
**Engineering:** [data-model: per user cache](../engineering/data-model.md#per-user-cache), [architecture: caching](../engineering/architecture.md#caching)  
**Depends on:** [T004](T004-database-access-and-migrations.md), [T020](T020-get-course-tool.md), [T021](T021-get-announcements-tool.md), [T022](T022-notifications-feed.md), [T023](T023-notification-detail.md), [T026](T026-get-group-chat-tool.md)

## What

Cache CMS results per user in Postgres with the plan's TTLs, show "cached N min ago", and support `refresh: true` on every tool.

## Why

Fewer CMS requests and faster answers, with per-user data never visible to another student (plan section 3).

## How

1. Add the `users` table (internal ID and `username_key`) and `cache_entries` as in [data-model](../engineering/data-model.md#per-user-cache). The username storage question is handled in [T054](T054-nt-hash-vault.md).
2. TTLs from the plan: course list 24 h; course page 30 min; previous-season course pages 7 days; notifications feed and unseen list 10 min; group chat 5 min. Notification detail 24 h (Q1).
3. Every cache read and write is keyed by the calling user's ID.
4. Add `refresh: true` to every tool.

## Acceptance criteria

- [ ] Each TTL is applied (tests with a fake clock).
- [ ] `refresh: true` bypasses the cache (test).
- [ ] User A's cache entry is never returned to user B (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What TTL applies to a single notification's details? The plan sets none ([P03](../prd/P03-announcements-notifications.md#open-questions)). | Answered | 24 hours. (2026-12-19) |
