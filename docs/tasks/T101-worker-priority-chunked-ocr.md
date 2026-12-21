---
id: T101
title: Worker job priority and chunked OCR
status: Blocked
milestone: M10
related_prds: [P10, P04]
related_decisions: [D14, D09, D15]
depends_on: [T083, T102]
pr: ""
issue: 226
---

# T101: Worker job priority and chunked OCR

**Related:** [P10](../prd/P10-file-reading-quality.md) (R13, R14), [P04](../prd/P04-file-reading.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 6, option I), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [testing: load test](../engineering/testing.md#load-test)  
**Depends on:** [T083](T083-reading-benchmark.md) and [T102](T102-concurrency-load-test.md) (the baseline report)

## What

The single worker stays responsive when many files arrive at once:

- **Priority:** jobs are claimed by priority (download and extraction before OCR before rendering), then due time, then id.
- **Small OCR batches:** OCR runs as jobs of about 5 pages or images each instead of one job per file, so a new extract job never waits more than one small batch.
- **Partial reads:** while OCR is pending, `read_file` returns the pages that already have text at once and lists the pages still waiting. This works for every file type that can need OCR: scanned PDFs, embedded images in PDF, PowerPoint and Word files, and images, including inside a ZIP.

It is independent of the reading changes [T084](T084-compact-page-text.md) to [T087](T087-mcp-prompts.md), but starts only after the baseline report ([D14](../tdr/D14-compact-complete-file-reading.md) decision 1).

## Why

In production ([D15](../tdr/D15-azure-container-apps-hosting.md)), one "full ML revision" request made many `read_file` calls answer `still_processing`. Today's code explains it:

- The worker (1 vCPU) runs one job at a time. `claim_job` (`store/jobs.py`) orders only by `run_after`, then `id`.
- `extract` queues **one** `ocr` job per file for all its scanned pages and large images (`worker/extract.py`). That job can run up to `OCR_TIMEOUT_SECONDS` (5 minutes, `worker/ocr.py`).
- Every extract job queued after it waits, even for a small text PDF.
- A file waiting for OCR is `processing`. `read_file` waits 20 seconds and then returns nothing, not even its pages with a text layer.

More worker containers or a bigger worker were rejected: there is 1 vCPU and extra cost ([D14](../tdr/D14-compact-complete-file-reading.md) option I).

## How

1. **Job priority.** Add an Alembic migration (`0017`) with a `priority` column on `jobs` (smallint, not null, with a default) and an index on queued jobs by (`priority`, `run_after`, `id`).
   - Values: `extract` 0, `ocr` 1, `render` 2. Lower is claimed first.
   - Existing queued rows get their kind's value in the migration.
   - `claim_job` orders by `priority`, `run_after`, `id`, and keeps `FOR UPDATE SKIP LOCKED`.
   - Every place that queues a job sets the priority from its kind:
     - `store/download.py` (extract);
     - `worker/extract.py` (OCR);
     - `store/render.py` (render).
2. **OCR batches.** When `extract` finds pages without a text layer or large embedded images, it queues OCR jobs of at most `OCR_BATCH_SIZE` items (about 5 pages or images; Q1), in page order. Each job uses today's payload shape (`pages`, `images`) with only its items.
   - Each batch runs in the child process as today, with its own time limit, and the 5-minute total per file is kept across batches (Q2).
   - Pages whose batch failed or ran out of time get the same notes as today. Pages without a text layer that weren't read make the file `failed`, as today; images not reached are skipped with a note, and the file is still `ready`.
   - Each batch writes its pages' text when it finishes (`save_ocr_text` per batch), so a page is readable as soon as its batch is done.
   - The file stays `processing` until its last batch is done. Then the file becomes `ready`, and `text_sha256` is computed once over all pages, as today. [T080](T080-archive-duplicate-hiding.md) still compares ready files only.
   - A batch retried after a crash rewrites only its own pages.
3. **Pending pages.** Record which pages still wait for OCR, as Q3 decides, so `read_file` and [T086](T086-outline-tool.md)'s file outline can list them without guessing.
4. **Partial reads.** When a file is `processing` but its extraction is done (its text pages are stored), `read_file` doesn't wait for OCR:
   - It returns the requested pages at once. Pages with text are shown as usual.
   - Pages still waiting are listed on one line in the chunk, for example `_Pages 7, 9: OCR still running — read this file again later for their text._`, never silently missing.
   - For pending embedded images, the line names the page: `_Page 4: image text still being read._`
   - The footer of the last chunk says the file is not complete yet and gives the call to read the pending pages again.

   A file whose extraction hasn't finished still gets `still_processing` ([T085](T085-token-budgeted-chunks.md) makes that message actionable). `view_page` renders a pending page from the original as today, and search covers the text read so far.
5. **Measure.** Rerun [T102](T102-concurrency-load-test.md) and [T083](T083-reading-benchmark.md). Add the before/after table to the PR (queue wait by job kind, first-time read p50 and p95, `still_processing` count, time until all files are ready), and update the recorded results.

## Acceptance criteria

- [ ] The migration adds `jobs.priority` with values set for queued rows, and upgrades and downgrades cleanly (migration test).
- [ ] An extract job queued behind a long OCR file is claimed before the remaining OCR batches of that file (test).
- [ ] With jobs of every kind queued, the claim order is extract, then OCR, then render, and within one priority by `run_after`, then `id` (test).
- [ ] A scanned file with 12 pages to OCR is split into batches of at most `OCR_BATCH_SIZE`, and each batch's text is readable when it finishes (test).
- [ ] A partial read of a file with OCR pending returns the pages with text at once and lists the pending pages in the agreed wording (test). This is checked for a scanned PDF and for a file with a pending embedded image.
- [ ] After the last batch, the file is `ready`, `text_sha256` equals the value the old single-job OCR gives for the same file, and [T080](T080-archive-duplicate-hiding.md) duplicate hiding and search tests pass unchanged (test).
- [ ] The per-file OCR time limit still holds across batches, and a timed-out batch gives today's notes and statuses (test).
- [ ] Still one worker; no new container or size change (review).
- [ ] The PR has the before/after table from [T102](T102-concurrency-load-test.md) and [T083](T083-reading-benchmark.md) against the baseline, and the recorded results are updated. Coverage stays 100%.

## Blockers

The baseline report ([T102](T102-concurrency-load-test.md)), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Batch size? Suggested: 5 items (pages or images) per OCR job, a constant `OCR_BATCH_SIZE`; T102 can tune it. | Open | |
| Q2 | Time limit per batch and per file? Suggested: each batch gets the time left of the file's 5-minute total, tracked in the batch payload (`deadline_at` set when the first batch is queued, counted only while a batch of the file is running). A batch that would start with no time left fails its pages as today. | Open | |
| Q3 | How are pending pages recorded? Suggested: derived from queued and running `ocr` jobs of the file (their payloads list the pages and images), so no new column is needed. Alternative: a boolean `file_pages.ocr_pending`. | Open | |
| Q4 | Priority of `render` against `ocr`? | Answered | Download and extract before OCR before rendering (owner). A `view_page` call waits at most one OCR batch. (2026-12-21) |
