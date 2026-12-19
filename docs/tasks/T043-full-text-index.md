---
id: T043
title: Full-text index
status: Blocked
milestone: M5
related_prds: [P05]
related_decisions: [D05]
depends_on: [T041, T042]
pr: ""
---

# T043: Full-text index

**Related:** [P05](../prd/P05-search-and-sync.md), [D05](../tdr/D05-postgres-storage-and-search.md)  
**Engineering:** [data-model: search](../engineering/data-model.md#search)  
**Depends on:** [T041](T041-per-user-cache.md), [T042](T042-file-access-rule.md)

## What

Add `search_docs` and the `tsvector` columns and GIN indexes, and fill them whenever announcements, items, notifications and file text are stored.

## Why

`search` needs one index across everything the student can see ([P05](../prd/P05-search-and-sync.md)).

## How

1. Add migrations for `search_docs` and the `file_pages.tsv` index.
2. Use the text-search configuration decided in Q1.
3. Index announcements, items and notifications per user; file text through `file_pages`.
4. Index group-chat messages only if Q2 says so.

## Acceptance criteria

- [ ] A phrase inside a lecture PDF page is found by a query (M5 milestone check).
- [ ] Rows are written per user and never shared (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which text-search configuration (`simple` or a language configuration)? Content is mostly English with some Arabic and German ([P05](../prd/P05-search-and-sync.md#open-questions), [D05](../tdr/D05-postgres-storage-and-search.md#open-points)). | Open | |
| Q2 | Are group-chat messages searchable? The plan lists announcements, items, notifications and files only ([P05](../prd/P05-search-and-sync.md#open-questions)). | Open | |
