---
id: T044
title: search tool
status: Ready
milestone: M5
related_prds: [P05]
related_decisions: [D05, D06]
depends_on: [T043, T015, T019]
pr: ""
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

- [ ] Hits are ranked and show their location (test).
- [ ] A file the student can't access never appears (test).
- [ ] Results come 10 hits per page with a correct next pointer (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How many hits per page does `search` return? | Answered | 10. (2026-12-19) |
