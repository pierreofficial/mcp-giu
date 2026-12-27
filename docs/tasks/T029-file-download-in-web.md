---
id: T029
title: File download in the web process
status: Done
milestone: M4
related_prds: [P04]
related_decisions: [D09, D06, D12]
depends_on: [T028, T027, T009, T017]
pr: "https://github.com/pierreofficial/mcp-giu/pull/130"
issue: 30
---

# T029: File download in the web process

**Related:** [P04](../prd/P04-file-reading.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T028](T028-file-store-tables.md), [T027](T027-job-table-and-worker.md), [T009](T009-user-context-session-pool.md), [T017](T017-course-page-parser.md)

## What

When a file isn't in the shared store yet, the web process downloads it with the calling student's CMS session, writes the bytes to the volume, creates the `files` row and queues an `extract` job.

## Why

Only the web process talks to the CMS ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)); a shared file is downloaded once for everyone.

## How

1. Resolve the file URL from the course page item (`contentId`).
2. If the URL already exists in `files`, don't download again.
3. Download through the allow-listed `GET /Uploads/...`, write to the volume, record size and `sha256`. The original stays on the volume after extraction ([D12](../tdr/D12-keep-originals-render-on-demand.md)).
4. Refuse files over 100 MB and stop downloads that take longer than 2 minutes (Q1).
5. Queue an `extract` job with the volume path only (no credentials in the payload).

## Acceptance criteria

- [x] A new file is downloaded once and an `extract` job is queued (fake CMS test). Evidence: `tests/integration/test_file_download.py::test_a_course_item_is_downloaded_once_and_queued_for_extraction` resolves item 5001 of the course page fixture, streams it to `originals/<sha256>.pdf` (size and `sha256` recorded) and finds one `files` row and one queued `extract` job; `test_concurrent_requests_for_a_new_file_download_it_once` sends two requests at once in one process and still sees one download, one row and one job. Two processes can both download the file, and still store one row and one job (`test_two_processes_downloading_the_same_new_file_share_one_row`, changed in [T153](T153-download-without-connection.md)).
- [x] A second request for the same URL doesn't download again (test). Evidence: `test_a_second_request_reuses_the_stored_file` (another student and another `FileDownloader`: one `/Uploads` request, `downloaded=False`).
- [x] The job payload contains no credential or cookie (test). Evidence: `test_the_job_payload_has_no_cookie_or_credential` (the payload is `{"path": ...}` only; no username, password, NT hash, cookie or authorization).
- [x] Files over 100 MB are refused with a clear error (test). Evidence: `test_a_file_over_the_limit_is_refused_and_leaves_nothing` (by Content-Length before reading, and while streaming without one: no row, no file left) and `tests/unit/test_download_original.py::test_the_default_limit_is_100_mb_and_says_so`.
- [x] A download that runs longer than 2 minutes is stopped with a clear error (test). Evidence: `test_a_download_over_the_time_limit_is_stopped_and_leaves_nothing` (a slow fake CMS against a short limit: no row, no file, and a later request still works) and `tests/unit/test_download_original.py::test_the_default_time_limit_says_2_minutes`.

## Implementation notes

- The service is `giu_cms_mcp.store.download`: `FileDownloader(engine, store, limits).ensure_course_file(user, page, content_id)` and `.ensure_file(user, url)` return a `StoredFile` (the `files` row, and whether this call downloaded it). `download_original(user, url, store, limits)` streams one file to the volume without touching the database. There is no `read_file` tool yet; the file tools ([T039](T039-read-file-tool.md), [T040](T040-view-page-tool.md)) call this service.
- Errors carry a design-system `code` and a message safe to show the student: `FileNotFound` (`not_found`), `UnsupportedFile` (`unsupported`), `FileTooLarge` (`too_large`), `DownloadTimedOut` and `FileDownloadError` (`cms_unavailable`). CMS errors (`CmsAuthError`, `RateLimitedError`, network errors) pass through for `cms_errors`.
- Limits are settings: `MAX_DOWNLOAD_BYTES` (default 104857600, 100 MB) and `DOWNLOAD_TIMEOUT_SECONDS` (default 120), read into `Settings.download_limits`. They have no `GIU_` prefix because the worker refuses every `GIU_*` variable ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
- The body is streamed in 64 KiB chunks to a temporary file in `originals/` (`FileStore.create`), hashed on the way, and renamed to `originals/<sha256>.<ext>` only when complete. A watchdog closes the response at the deadline so a stalled read can't outlive it.
- One download per URL in the process, with a per-URL `asyncio.Lock`. No database connection is held during the download ([T153](T153-download-without-connection.md); before that, a Postgres advisory lock held one, and 16 downloads at once used up the pool). Two processes can both download a new file: `files.url` is unique (`ON CONFLICT DO NOTHING`), so the second uses the first's row and queues nothing. The `files` row and its `extract` job are committed together.
- Videos (`.mp4`, `.mkv`, `.wmv`...) are refused as `unsupported` without a request: whether to download them is waiting on a decision.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the size limit for one download, and the download timeout? ([P04](../prd/P04-file-reading.md#open-questions), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md#open-points)) | Answered | 100 MB per download; 2-minute download timeout. (2026-12-19) |
