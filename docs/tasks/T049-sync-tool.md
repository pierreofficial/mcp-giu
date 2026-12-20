---
id: T049
title: sync tool
status: In Review
milestone: M5
related_prds: [P05]
related_decisions: [D09]
depends_on: [T029, T043]
pr: "https://github.com/pierreofficial/mcp-giu/pull/165"
issue: 50
---

# T049: sync tool

**Related:** [P05](../prd/P05-search-and-sync.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [data-model: jobs](../engineering/data-model.md#jobs)  
**Depends on:** [T029](T029-file-download-in-web.md), [T043](T043-full-text-index.md)

## What

Add `sync(course?, season?, include_files?)`: pre-fetch course pages and optionally download files so `search` covers everything, returning progress. The work runs in slices inside the student's requests (see Implementation notes).

## Why

Search only covers what has been fetched ([P05](../prd/P05-search-and-sync.md)).

## How

1. Fetch course pages (respecting the rate limiter) and index them.
2. With `include_files`, download files in the web process and queue extraction jobs.
3. Progress is computed from `files` and `jobs` for the user's accessible files.
4. If the CMS session expires mid-sync, stop, save the sync position for the user, and resume on the student's next tool call (Q1). Never keep the vault key to continue in the background. Add the migration for `sync_state` ([data-model](../engineering/data-model.md#sync_state)).
5. Progress output says when sync is paused until the next call.

## Acceptance criteria

- [x] `sync` returns progress, and a second call shows it advancing (test). Evidence: `tests/integration/test_sync_tool.py::test_sync_goes_on_a_step_per_call_until_done` (one step per call: the first `sync` shows CSEN 401 fetched, MATH 000 next and "Paused because this call's time for syncing is up"; a `list_courses` call goes on with it; the next `sync` shows both pages fetched and done, with no page fetched again).
- [x] After sync, a phrase in a synced file is found by `search`. Evidence, at the index level: `test_after_a_sync_with_files_a_phrase_in_a_file_is_found` syncs `include_files`, runs the worker's jobs, then finds `"shortest paths"` in the synced PDF's `file_pages.tsv` with `search_query`, for the user's readable files only (`readable_by`), and the next `sync` reports the file searchable. The `search` tool isn't on main yet; the tool-level check follows [T044](T044-search-tool.md).
- [x] The rate limiter is respected (test). Evidence: `test_sync_keeps_requests_for_the_student_under_the_rate_limit` (a small burst: the sync pauses with "keeping the rest of this minute's CMS requests for you" and leaves `RESERVED_REQUESTS`; the student's next call still works and the sync stays paused rather than using what's left). `tests/unit/test_rate_limiter.py::test_available_counts_what_acquire_would_allow_without_using_it` covers `RateLimiter.available`.
- [x] A session expiry mid-sync saves the position, and the next tool call resumes from it (fake CMS test). Evidence: `test_a_sync_stops_when_the_session_ends_and_resumes_on_the_next_call` (the credential source asks to reconnect after the course page: `sync_state` keeps course 0, file 0, reason `session`, nothing downloaded; after the student reconnects, `list_courses` finishes the sync and the PDF is downloaded).
- [x] No vault key or NT hash is kept after the request that started or resumed the sync ends (test). The sync runs only inside the student's requests (the `sync` call, then a short slice after each later successful tool call), never as a background task, so nothing holds credentials for it once a request ends. Evidence: `test_sync_state_holds_no_credential` (the stored row has the course scope and position only: no username, password or NT hash), and the session test above (a paused sync does nothing until the student's next request brings their credentials). Sync reads credentials only through the request's own `UserContext` and stores no copy.

## Implementation notes

- A `sync` call works for up to `SYNC_SECONDS` (20 s), then each later successful tool call of the student continues a paused sync for up to `RESUME_SECONDS` (5 s), after the tool's result is made (`_MeteredServer.call_tool`). A failure there is logged as `sync_resume_failed` and never changes the result.
- Before each step the sync checks the student's rate limit and pauses when `RESERVED_REQUESTS` (4) or fewer requests are left, so it never hits `rate_limited` itself and the student's own calls keep working. It also pauses on a CMS session end, the kill switch and a CMS that doesn't answer, and says why.
- Course pages are read with `read_course_page`, like `get_course`, so file links, announcements and search documents are recorded the same way. Files are downloaded with `FileDownloader.ensure_file` (never videos), which queues extraction. Missing, too large or undownloadable files are skipped and counted.
- Calling `sync` again with the same scope continues a paused sync, or only shows a sync finished within `COURSE_PAGE_TTL`; otherwise it starts over. Progress counts only files the student has a `file_access` record for.
- `sync_state` is migration `0014` (one row per user, deleted with the user).
## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The vault key is only in the student's token, so after the CMS session expires mid-sync the server can't log in again until the next request. What happens then, and how is it reported? ([P05](../prd/P05-search-and-sync.md#open-questions)) | Answered | Stop and save the sync position, then resume on the student's next tool call. Never keep a key around to continue in the background. (2026-12-19) |
