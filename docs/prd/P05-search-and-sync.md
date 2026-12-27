---
id: P05
title: Search and sync
status: Approved
last_updated: 2026-12-27
related_tdrs: [D05, D06, D09]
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
| R3 | Search uses Postgres full-text search (`tsvector`) with the `simple` configuration ([D05](../tdr/D05-postgres-storage-and-search.md)). Hits with all the words as written come first. When there are fewer than 10, hits with other forms of the words (singular, plural, verb endings) or with only some of them follow, and the reply says which is which ([T151](../tasks/T151-skills-and-search.md)). Group-chat messages are never indexed (privacy) |
| R4 | File text hits come from the shared file cache, but only for files the student has access to by the access rule ([D06](../tdr/D06-shared-file-cache-access-rule.md)). A student never gets a hit from another student's per-user data |
| R5 | `search` only covers what has been fetched or synced. Its response says how much is covered (for example which courses have been synced, and whether files were included). With a `course`, it also says when files of the course are not read yet, names up to 10 of them and says results are incomplete, with hits or without ([T086](../tasks/T086-outline-tool.md), [T163](../tasks/T163-load-course-on-open.md)). It first waits a few seconds for the unread files closest to the question. It never says something isn't there while files are unread, and without a hit it reads the course page again before it says so. File hits come only from files that are on the course page now ([D06](../tdr/D06-shared-file-cache-access-rule.md)) |
| R6 | `sync(course?, season?, include_files?)` pre-fetches course pages, and optionally file text, so `search` covers everything. By default it syncs all current courses without files |
| R7 | `sync` returns progress (courses done, files queued, files processed). Calling it again shows progress; it doesn't start duplicate work. Page fetches and downloads run inside the `sync` call and, for a short time, after the reply to it and to the student's later calls (R10); text extraction runs as worker jobs ([T049](../tasks/T049-sync-tool.md), [T163](../tasks/T163-load-course-on-open.md)) |
| R8 | CMS page fetches and file downloads for `sync` are done by the web process with the student's own CMS session ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). They obey the per-user and global rate limits toward the CMS. File downloads after a reply have their own allowance of 40 a minute per student, inside the unchanged global limit (owner, 2026-12-27, [T163](../tasks/T163-load-course-on-open.md)) |
| R9 | Long result lists follow the chunking convention ([design-system](../engineering/design-system.md#chunking)). `search` returns 10 hits per page |
| R10 | Opening a course (`get_course`, `outline`, `search` with a `course`, `read_file`, `view_page`) loads the rest of that course's files after the reply, for a short bounded time, over the CMS session already open for the student (owner, 2026-12-27, [T163](../tasks/T163-load-course-on-open.md); limits in [operations](../engineering/operations.md#course-loading)). Nothing else is loaded without being asked: a `sync` of other courses runs only when the student's assistant calls it. One switch turns the automatic loading off |
| R11 | If the CMS session expires during `sync` or the loading after a reply, it stops and saves its position, then resumes on the student's next tool call. The server never keeps a vault key to continue in the background. The opt-in notifications copy proposed in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) is never used for `sync` either |

## Non-goals

- Semantic or embedding-based search (not in the plan; full-text search first). [T151](../tasks/T151-skills-and-search.md)'s measurement left no clear gap for it to fill.
- Searching other students' data, or any group chat (chat messages are not indexed, for privacy).
- Continuous background syncing. Loading ends a short time after the student's last call (R10).

## Acceptance criteria

- [x] A phrase inside a lecture PDF fixture is found by `search` with its course, week and page (M5). Evidence: `tests/integration/test_search_tool.py::test_a_file_page_hit_says_where_it_is_and_how_to_open_it` ([T044](../tasks/T044-search-tool.md)).
- [x] A phrase in an announcements fixture and one in a notification fixture are both found. Evidence: `tests/integration/test_search_tool.py::test_course_page_hits_rank_a_title_match_first` and `test_a_notification_read_from_the_feed_is_found` ([T044](../tasks/T044-search-tool.md)).
- [x] Two fake users: user B gets no hits from user A's per-user data or from files only A has access to (isolation test, M5). Evidence: `tests/integration/test_search_tool.py::test_a_file_the_user_cannot_read_never_appears` ([T044](../tasks/T044-search-tool.md)).
- [ ] `sync(include_files=true)` on a fixture course queues file jobs, reports progress, and a second call doesn't duplicate jobs.
- [ ] `search` before any sync says its coverage is partial.

## Open questions

None.

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| Are group-chat messages searchable? | No, for privacy (R3) |
| Search language configuration | `simple`, with looser matches when there are few hits (R3) |
| Hits per page for `search` | 10 (R9) |
| What happens when the CMS session expires mid-sync | Stop and save the sync position, then resume on the student's next tool call. Never keep a key to continue in the background (R11) |

### Decided (2026-12-27)

| Question | Decision |
|---|---|
| May a course load without being asked? | Yes, for a short time after the reply that opened it (R10, owner, [T163](../tasks/T163-load-course-on-open.md)) |
| How many downloads in a row? | Up to 40 per student; the server-wide limit doesn't change (R8, owner, [T163](../tasks/T163-load-course-on-open.md)) |

## Related

- TDRs: [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [data-model](../engineering/data-model.md#search), [architecture](../engineering/architecture.md)
- PRD: [P09](P09-student-archive.md): the student archive has its own tool, `search_archive`. `search` stays CMS-only ([T081](../tasks/T081-search-archive-tool.md))
- Milestone: M5
