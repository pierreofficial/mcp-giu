---
id: P05
title: Search and sync
status: Approved
last_updated: 2026-12-19
related_tdrs: [T05, T06, T09]
---

# P05: Search and sync

## Problem

A student often remembers *what* they're looking for but not *where* it is: "Which lecture covered pipelining?", "Where did the instructor mention the bonus?", "Was the deadline in the announcements or in a notification?". The CMS has no search across courses, weeks, announcements and file contents. Opening every course and every PDF to find one phrase is not practical, even for an assistant.

## Users

All students. Mostly during revision and when looking for a half-remembered detail.

## User stories

1. As a student, I ask "Which lecture covered pipelining?" and the assistant finds the slide deck and the slide where it appears, across all my current courses.
2. As a student, I ask "Where did they mention the bonus assignment in CSEN 401?" and the search covers the announcements, item titles and descriptions, notifications and file text of that course.
3. As a student revising for a retake, I say "Sync last season's Digital Logic course including files" so the next searches also cover last season's PDFs.
4. As a student, I ask a search question before syncing and the assistant tells me the search only covered what's been fetched so far, and offers to run `sync`.

## Requirements

| # | Requirement |
|---|---|
| R1 | `search(query, course?)` returns ranked hits across the calling student's announcements, course items (titles and descriptions), notifications, and the text of files they can see |
| R2 | Each hit says where it is: course, week, item and `contentId`, page or slide number for files, and a short snippet. The AI can go straight to `read_file` or `view_page` |
| R3 | Search uses Postgres full-text search (`tsvector`) ([T05](../tdr/T05-postgres-storage-and-search.md)) |
| R4 | File text hits come from the shared file cache, but only for files the student has access to by the access rule ([T06](../tdr/T06-shared-file-cache-access-rule.md)). A student never gets a hit from another student's per-user data |
| R5 | `search` only covers what has been fetched or synced. Its response says how much is covered (for example which courses have been synced, and whether files were included) |
| R6 | `sync(course?, season?, include_files?)` pre-fetches course pages, and optionally file text, so `search` covers everything. By default it syncs all current courses without files |
| R7 | `sync` runs as background jobs and returns progress (courses done, files queued, files processed). Calling it again shows progress; it doesn't start duplicate work |
| R8 | CMS page fetches and file downloads for `sync` are done by the web process with the student's own CMS session ([T09](../tdr/T09-web-owns-cms-worker-has-no-credentials.md)). They obey the per-user and global rate limits toward the CMS |
| R9 | Long result lists follow the chunking convention ([design-system](../engineering/design-system.md#chunking)) |
| R10 | `sync` is never triggered automatically in the background. It runs only when the student's assistant calls it |

## Non-goals

- Semantic or embedding-based search (not in the plan; full-text search first).
- Searching other students' data or the group chat of courses the student isn't in.
- Continuous background syncing.

## Acceptance criteria

- [ ] A phrase inside a lecture PDF fixture is found by `search` with its course, week and page (M5).
- [ ] A phrase in an announcements fixture and one in a notification fixture are both found.
- [ ] Two fake users: user B gets no hits from user A's per-user data or from files only A has access to (isolation test, M5).
- [ ] `sync(include_files=true)` on a fixture course queues file jobs, reports progress, and a second call doesn't duplicate jobs.
- [ ] `search` before any sync says its coverage is partial.

## Open questions

| Question | Owner / when to decide |
|---|---|
| Whether group-chat messages are searchable (the plan lists announcements, items, notifications and files only; chat is not listed) | M5. Default: not searchable |
| Search language configuration. Content is mostly English, with some Arabic and German; the `tsvector` configuration (for example `simple` vs `english`) affects matching | M5 |
| The web process can keep downloading for a long `sync` only while the student's CMS session is alive. If the session expires mid-sync, the server can't log in again until the student's next request (the vault key is only in the token). How progress is reported in that case | M5 |

## Related

- TDRs: [T05](../tdr/T05-postgres-storage-and-search.md), [T06](../tdr/T06-shared-file-cache-access-rule.md), [T09](../tdr/T09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [data-model](../engineering/data-model.md#search), [architecture](../engineering/architecture.md)
- Milestone: M5
