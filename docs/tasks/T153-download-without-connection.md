---
id: T153
title: Download files without holding a database connection
status: In Review
milestone: M7
related_prds: [P04]
related_decisions: [D06, D09, D15, D18]
depends_on: [T029, T143]
pr: "https://github.com/pierreofficial/mcp-giu/pull/369"
issue: 368
---

# T153: Download files without holding a database connection

**Related:** [P04](../prd/P04-file-reading.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Depends on:** [T029](T029-file-download-in-web.md), [T143](T143-wait-instead-of-refusing.md)

## What

Students opening many new files at once no longer freeze the server.

## Why

`FileDownloader.ensure_file` opened a database connection, took an advisory lock and kept both for the whole CMS download. During the download, `cms_get` reads the student's credentials from the vault, which needs a second connection from the same pool. The pool has 15. With 16 downloads at once, every connection was held by a download that waited for another one, until SQLAlchemy's 30-second timeout. Every other student's database call waited too.

A bigger pool only moves the number of students at which this happens.

Owner request (2026-12-27): fix all the known problems and make the server as fast and efficient as possible.

## How

1. `ensure_file` keeps the student's rate limit wait first (T143) and the per-URL `asyncio.Lock`. Under that lock it looks the URL up, downloads with no connection open, then inserts the row and its job in one short transaction.
2. The Postgres advisory lock is gone. It only prevented a second download by another process, and `files.url` is already unique: the second process's insert waits for the first's commit, finds the row and queues nothing. Production runs one `web` replica, so the second download is rare.
3. An original already on the volume isn't replaced: its name is the hash of its content, so the bytes are the same. If a rename fails because another process just wrote that name, the file counts as stored. On the SMB share, replacing an open file can fail ([D15](../tdr/D15-azure-container-apps-hosting.md)).

## Acceptance criteria

- [x] No database connection is held while the CMS is contacted. Evidence: `tests/integration/test_file_download.py::test_more_downloads_than_the_pool_has_connections_all_succeed` (4 downloads, a pool of 1, credentials read from the same pool) fails on the old code.
- [x] Two requests for the same new URL in one process download it once. Evidence: `test_concurrent_requests_for_a_new_file_download_it_once`.
- [x] Two processes downloading the same URL both succeed, with one `files` row and one `extract` job. Evidence: `test_two_processes_downloading_the_same_new_file_share_one_row`.
- [x] Writing the same content twice is safe and leaves nothing partial. Evidence: `test_content_already_on_the_volume_is_not_replaced`, `test_a_rename_that_loses_to_another_process_still_stores_the_file`, and T029's tests for refused and stopped downloads.
- [x] The student's rate limit wait still comes before the per-URL lock. Evidence: T143's tests in the same file.
- [x] 16, 20 and 40 students no longer time out. Evidence: the measurement below.

## Measurement

The production image with 0.5 CPU and 1 GiB, 8 default threads, a real Postgres and vault, and a fake CMS that takes 0.35 s per answer. Each student is already logged in and opens a different new file at the same moment. Three runs each. "Other database call" is the longest `SELECT 1` from the same pool during the run, which is what a student who opens no file would feel.

With the shared cap of 5 CMS requests a second, as in production:

| Students | Before: slowest | Before: `TimeoutError` | Before: other database call | After: slowest | After: `TimeoutError` | After: other database call |
|---|---|---|---|---|---|---|
| 14 | 3.4-3.6 s | 0 | 0.2-0.4 s | 3.6-3.8 s | 0 | 0.2-0.3 s |
| 16 | 35-64 s | 7-10 | 30-44 s | 3.9-4.6 s | 0 | 0.3-0.5 s |
| 20 | 66-69 s | 13-16 | 44 s | 3.9-4.0 s | 0 | 0.3 s |
| 40 | 154-155 s | 33 | 86 s | 5.3-5.7 s | 0 | 0.3-0.5 s |

After the change, 15 files are downloaded in each run of 16, 20 and 40 students. The other 1, 5 and 25 students get the existing "try again" answer (`RateLimitedError`) within the times above. This is the shared cap, not the pool: it lets 5 requests go at once and the next 10 wait up to 2 seconds. Before the change, 4 to 9 files were downloaded.

With the cap raised to 100 requests a second, to see whether anything else stops a download:

| Students | After: slowest | After: files downloaded | After: other database call |
|---|---|---|---|
| 16 | 4.0-4.6 s | 16 of 16 | 0.6-0.8 s |
| 20 | 4.5-5.8 s | 20 of 20 | 0.3-1.4 s |
| 40 | 11.4-12.4 s | 40 of 40 | 0.9-3.0 s |
| 40, none logged in yet (two runs) | 13.2-15.9 s | 40 of 40 | 1.3-1.7 s |

Measured on a PC with Docker Desktop, which makes work spread over many threads slower than on an Azure machine ([T162](T162-web-on-one-core.md)). Other tests ran on the same PC, so small differences between runs mean nothing.

## The same problem elsewhere

No other place in the web process waits for the network or for a second connection from the same pool while it holds one, except the login guard:

- `auth/login_guard.py` holds a connection through the NTLM handshake on purpose ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2.4). Nothing inside that transaction asks the same pool for another: the flags use the open connection, and the kill switches and the shared rate budget have their own pools. So it can't lock up. But more than 15 first logins at once make other database calls wait for a handshake to finish.

## Blockers

None.

## Open questions

- More than 15 new files in one burst still get "try again" from the shared CMS cap. Whether they should wait longer is a separate decision.
- If a file changes on the CMS while two processes download it, the second one's complete copy stays on the volume without a row. It isn't deleted, because another URL's row can use the same content.
