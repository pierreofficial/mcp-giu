---
id: T044
title: search tool
status: In Review
milestone: M5
related_prds: [P05]
related_decisions: [D05, D06]
depends_on: [T043, T015, T019]
pr: "https://github.com/pierreofficial/mcp-giu/pull/164"
issue: 45
---

# T044: search tool

**Related:** [P05](../prd/P05-search-and-sync.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [data-model: search](../engineering/data-model.md#search), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T043](T043-full-text-index.md), [T015](T015-tool-output-helpers.md), [T019](T019-course-argument-resolution.md)

## What

Add `search(query, course?)`: ranked hits across the student's announcements, items, notifications and the text of files they can see, chunked.

## Why

Students ask where something was mentioned without knowing the course or file ([P05](../prd/P05-search-and-sync.md)).

## How

1. Union `search_docs` (by `user_id`) with `file_pages` joined through `file_access` (by `user_id`).
2. Each hit shows its location (course, week, `contentId`, page) and a snippet.
3. 10 hits per page (Q1), with a next pointer.
4. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] Hits are ranked and show their location (test). Evidence: `tests/integration/test_search_tool.py::test_a_file_page_hit_says_where_it_is_and_how_to_open_it`, `test_course_page_hits_rank_a_title_match_first` and `test_a_notification_read_from_the_feed_is_found`; rendering in `tests/unit/test_search_results.py`.
- [x] A file the student can't access never appears (test). Evidence: `tests/integration/test_search_tool.py::test_a_file_the_user_cannot_read_never_appears` (two users; a cached file one of them may read and one neither may).
- [x] Results come 10 hits per page with a correct next pointer (test). Evidence: `tests/integration/test_search_tool.py::test_hits_come_10_at_a_time_with_the_call_for_the_next`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How many hits per page does `search` return? | Answered | 10. (2026-12-19) |
| Q2 | How does the AI get hits past the first 10? The plan gives only `search(query, course?)` and a next pointer. Proposed: an `offset` argument (hits to skip, default 0), as `get_notifications` has; the footer's "Next" call sets it. `refresh` is accepted like every tool but only rereads the course list for `course`: the search itself never calls the CMS. | Answered | Accepted as proposed (coordinator, 2026-12-20). |
| Q3 | Which seasons does `course` cover? Proposed: the course is resolved like `get_course`, and hits of that `courseId` in any season are kept, since a student searching a course they took last season expects those hits. Notifications indexed without a `courseId` are left out by `course`. | Answered | Accepted as proposed (coordinator, 2026-12-20). |
| Q4 | How are hits ranked? Proposed: `ts_rank` with weights title 1.0, body 0.4 (the `A`/`B` weights of the index) (file text counts as body) and length normalization 1, so a title match ranks above a body match; ties are broken by document key, then page, so pages of results never overlap. | Answered | Accepted as proposed (coordinator, 2026-12-20). |
| Q5 | How long may `query` be? Proposed: at most 500 characters after collapsing whitespace; longer queries are refused with a `not_found` error asking for a few words. | Answered | Accepted as proposed (coordinator, 2026-12-20). |
| Q6 | How does the reply say what is covered ([P05](../prd/P05-search-and-sync.md) R5) before `sync` exists? Proposed: every reply opens with a line counting the course pages (with their codes), notifications and files searched, and says other courses, seasons and files are not searched until opened. `sync` ([P05](../prd/P05-search-and-sync.md) R6) can extend the line. | Answered | Accepted as proposed (coordinator, 2026-12-20). |
