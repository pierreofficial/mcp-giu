---
id: T041
title: Per-user cache with TTLs
status: In Review
milestone: M5
related_prds: [P02, P03, P06]
related_decisions: [D05]
depends_on: [T004, T020, T021, T022, T023, T026]
pr: "https://github.com/pierreofficial/mcp-giu/pull/158"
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

- [x] Each TTL is applied (tests with a fake clock). Evidence: `test_each_tool_is_served_from_the_cache_until_its_ttl` in `tests/unit/test_cached_tools.py` calls every cached tool (`list_courses` current, `all` and a season; `get_course` current season 30 min and previous season 7 days; `get_announcements` for one and every course; `get_notifications` 10 min; `get_notification` 24 h; `get_group_chat` 5 min) and checks that one minute before the TTL the CMS is not read and the answer is the fresh one plus `_Cached N min ago…_`, and that at the TTL the CMS is read again. On Postgres, `tests/integration/test_user_cache.py` checks expiry, age, replacement and the sweep with a fake clock. The unseen list's TTL (10 min) and key are defined in `store/cache.py` for [T048](T048-overview-tool.md); no tool reads that list yet.
- [x] `refresh: true` bypasses the cache (test). Evidence: `test_refresh_reads_the_cms_again_and_restarts_the_ttl` (every cached read of the call goes to the CMS, the fresh result is stored and its age restarts). Every tool takes `refresh` (`list_courses`, `get_course`, `get_announcements`, `get_notifications`, `get_notification`, `get_group_chat`, `read_file`, `view_page`); `test_cached_line_comes_before_the_next_chunk_call` checks that the cached line precedes the footer.
- [x] User A's cache entry is never returned to user B (test). Evidence: `test_one_users_entry_is_never_returned_to_another` (unit, through `UserContext`) and `test_users_never_see_each_others_entries` (Postgres); entries are deleted with their user (`test_deleting_a_user_deletes_their_entries`).

## Notes

- Storage: `cache_entries` (migration `0010`, `store/cache.py`); the `users` table already existed since [T054](T054-nt-hash-vault.md). Tools read through `UserContext.cached(key, ttl, adapter, read)` ([architecture](../engineering/architecture.md#caching)).
- A previous season's course page gets the 7-day TTL; the current season's gets 30 minutes.
- Group chat pages are cached per position: `chat:<course>:<season>:newest:<limit>` and `chat:<course>:<season>:before:<postId>:<limit>`.
- Errors are never cached. When the database is unavailable, or an entry can't be read back, the call reads the CMS (`test_an_unreachable_cache_falls_back_to_the_cms`, `test_an_unreadable_entry_is_read_again`, `test_errors_are_not_cached`).
- A course, season or file missing from cached data is looked up fresh once before not found is reported (`test_a_course_missing_from_the_cached_list_is_looked_up_fresh`), so a new course or file doesn't wait for the TTL.
- The worker's hourly retention sweep deletes expired entries (`test_the_retention_sweep_deletes_only_expired_entries`).
- Dev mode caches too, under one fixed `users` row added on first write.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What TTL applies to a single notification's details? The plan sets none ([P03](../prd/P03-announcements-notifications.md#open-questions)). | Answered | 24 hours. (2026-12-19) |
