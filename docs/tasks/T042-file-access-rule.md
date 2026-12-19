---
id: T042
title: File access rule
status: Blocked
milestone: M5
related_prds: [P04, P08]
related_decisions: [D06]
depends_on: [T041, T039, T040]
pr: ""
---

# T042: File access rule

**Related:** [P04](../prd/P04-file-reading.md), [P08](../prd/P08-privacy-and-trust.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [data-model: file_access](../engineering/data-model.md#file_access)  
**Depends on:** [T041](T041-per-user-cache.md), [T039](T039-read-file-tool.md), [T040](T040-view-page-tool.md)

## What

Add `file_access` and enforce it: a student gets shared file content only if the file's link appeared in a course page fetched with their own CMS session.

## Why

Shared files are downloaded once, but must not leak to students who can't see them ([D06](../tdr/D06-shared-file-cache-access-rule.md)).

## How

1. Add the migration for `file_access`.
2. Record a row each time a course page fetched for the user contains a file link.
3. `read_file`, `view_page` and file search hits join through `file_access`; no row returns `not_found`.
4. Handle access-record expiry as decided in Q1.

## Acceptance criteria

- [ ] A student without an access row gets `not_found` for a cached file (test).
- [ ] Fetching the course page grants access (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Do access records expire (for example when the student's data is deleted, or when a course page no longer shows the link)? [D06](../tdr/D06-shared-file-cache-access-rule.md#open-points) proposes a default but it is not decided. | Open | |
