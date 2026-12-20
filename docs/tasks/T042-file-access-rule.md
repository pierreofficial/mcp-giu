---
id: T042
title: File access rule
status: In Review
milestone: M5
related_prds: [P04, P08]
related_decisions: [D06]
depends_on: [T041, T039, T040]
pr: "https://github.com/pierreofficial/mcp-giu/pull/159"
issue: 43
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
4. Access records don't expire (Q1). Fetching the course page again refreshes the record (`last_seen_at`). Records are deleted only with the student's personal data ([T057](T057-disconnect-and-delete.md)).

## Acceptance criteria

- [x] A student without an access row gets `not_found` for a cached file (test: `test_a_stored_file_is_not_found_for_a_student_without_a_record`, `test_a_recorded_link_is_readable_by_that_student_only`).
- [x] Fetching the course page grants access (test: `test_get_course_records_every_file_link_on_the_page`, `test_a_course_page_grants_each_file_link_once_and_no_video`).
- [x] Fetching it again refreshes `last_seen_at`; no record is removed by age (test: `test_seeing_a_link_again_keeps_first_seen_and_updates_the_rest`, `test_records_never_expire_and_go_with_the_student`).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Do access records expire (for example when the student's data is deleted, or when a course page no longer shows the link)? [D06](../tdr/D06-shared-file-cache-access-rule.md#open-points) proposes a default but it is not decided. | Answered | No expiry. Records are refreshed whenever the course page is fetched again. (2026-12-19) |
