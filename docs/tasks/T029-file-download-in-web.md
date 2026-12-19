---
id: T029
title: File download in the web process
status: Blocked
milestone: M4
related_prds: [P04]
related_decisions: [D09, D06]
depends_on: [T028, T027, T009, T017]
pr: ""
---

# T029: File download in the web process

**Related:** [P04](../prd/P04-file-reading.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T028](T028-file-store-tables.md), [T027](T027-job-table-and-worker.md), [T009](T009-user-context-session-pool.md), [T017](T017-course-page-parser.md)

## What

When a file isn't in the shared store yet, the web process downloads it with the calling student's CMS session, writes the bytes to the volume, creates the `files` row and queues an `extract` job.

## Why

Only the web process talks to the CMS ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)); a shared file is downloaded once for everyone.

## How

1. Resolve the file URL from the course page item (`contentId`).
2. If the URL already exists in `files`, don't download again.
3. Download through the allow-listed `GET /Uploads/...`, write to the volume, record size and `sha256`.
4. Apply the size limit and timeout decided in Q1.
5. Queue an `extract` job with the volume path only (no credentials in the payload).

## Acceptance criteria

- [ ] A new file is downloaded once and an `extract` job is queued (fake CMS test).
- [ ] A second request for the same URL doesn't download again (test).
- [ ] The job payload contains no credential or cookie (test).
- [ ] Files over the limit are refused with a clear error (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the size limit for one download, and the download timeout? ([P04](../prd/P04-file-reading.md#open-questions), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md#open-points)) | Open | |
