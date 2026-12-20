---
id: T050
title: Isolation test suite
status: Ready
milestone: M5
related_prds: [P08]
related_decisions: [D06]
depends_on: [T041, T042, T044, T045]
pr: "https://github.com/pierreofficial/mcp-giu/pull/169"
issue: 51
---

# T050: Isolation test suite

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests), [security: isolation](../engineering/security.md#isolation)  
**Depends on:** [T041](T041-per-user-cache.md), [T042](T042-file-access-rule.md), [T044](T044-search-tool.md), [T045](T045-announcement-change-tracking.md)

## What

Add a test suite with two fake users that calls every tool and proves neither ever sees the other's cache, announcement history, search results or files.

## Why

Per-user data must never be visible to another student; M5 is done only when isolation tests pass.

## How

1. Use the fake CMS with two accounts that see different courses and files.
2. Call every tool as each user and assert no leak.
3. Run in CI.

## Acceptance criteria

- [x] The suite covers every tool. Evidence: `tests/integration/test_isolation.py` has a case for each of `list_courses`, `get_course`, `get_announcements`, `overview`, `get_notifications`, `get_notification`, `get_group_chat`, `read_file`, `view_page`, `search`, `sync` and `search_archive` (the shared archive, scoped by each student's own course list), each run with two fake students on their own fake CMS (different courses, file and announcement text), in both orders. `test_every_registered_tool_has_an_isolation_case` compares the server's registered tools with the covered ones, so a new tool without an isolation case fails the suite.
- [x] It fails if a `user_id` filter is removed (checked by a deliberate break once). Evidence: five scratch PRs ([#170](https://github.com/pierreofficial/mcp-giu/pull/170)–[#174](https://github.com/pierreofficial/mcp-giu/pull/174), closed, never merged) each removed one filter: the cache read (`store/cache.py`), the file access check (`store/access.py`), the announcement history (`store/announcements.py`), the search documents (`store/search.py`) and the sync state load (`store/sync.py`). The suite failed every time: 20 isolation cases for the cache, `test_a_stored_file_needs_the_callers_own_access_record` for access, `test_announcement_history` and `test_overview` for the history, `test_search_finds_only_the_callers_own_content` for search and `test_sync_state_and_its_resume_are_per_student` for sync.
- [x] It passes in CI. Evidence: all three CI jobs pass on [#169](https://github.com/pierreofficial/mcp-giu/pull/169); the suite runs in "Tests with Postgres".

## Blockers

None.

## Open questions

None.
