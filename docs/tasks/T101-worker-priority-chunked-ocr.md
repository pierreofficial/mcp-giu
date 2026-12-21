---
id: T101
title: Worker job priority and chunked OCR
status: In Review
milestone: M10
related_prds: [P10, P04]
related_decisions: [D14, D09, D15]
depends_on: [T083, T102]
pr: "https://github.com/pierreofficial/mcp-giu/pull/228"
issue: 226
---

# T101: Worker job priority and chunked OCR

**Related:** [P10](../prd/P10-file-reading-quality.md) (R13, R14), [P04](../prd/P04-file-reading.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 6, option I), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [testing: load test](../engineering/testing.md#load-test)  
**Depends on:** [T083](T083-reading-benchmark.md) and [T102](T102-concurrency-load-test.md) (the baseline report)

## What

The single worker stays responsive when many files arrive at once:

- **Priority:** jobs are claimed by priority (download and extraction first, then the page images `view_page` waits for, then OCR; Q5), then due time, then id.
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
   - Values: `extract` 0, `render` 1, `ocr` 2 (Q5). Lower is claimed first. `JOB_PRIORITY` in `store/jobs.py` holds them.
   - Existing queued rows get their kind's value in the migration.
   - `claim_job` orders by `priority`, `run_after`, `id`, and keeps `FOR UPDATE SKIP LOCKED`.
   - Every place that queues a job sets the priority from its kind, through `queue_job`:
     - `store/download.py` and `archive/importer.py` (extract);
     - `worker/extract.py` (OCR);
     - `store/render.py` (render).
   - A second partial index on (`file_id`, `kind`) for queued and running jobs serves the pending-pages lookup (step 3).
2. **OCR batches.** When `extract` finds pages without a text layer or large embedded images, it queues OCR jobs of at most `OCR_BATCH_SIZE` items (about 5 pages or images; Q1), in page order. Each job uses today's payload shape (`pages`, `images`) with only its items.
   - Each batch runs in the child process as today, with its own time limit, and the 5-minute total per file is kept across batches (Q2): the payload's `ocr_seconds_left` starts at 300, and when a batch ends, the time it used is taken off the file's batches still queued.
   - The worker keeps a file's child from one of its batches to the next (`OcrProcess`), so the OCR models load once per file as before batching. The load test showed why: a new child per batch costs a few seconds per batch, about as long as OCR of a few pages, and the single worker can't run an extract job meanwhile. A child never holds two files. It is stopped when a batch of another file starts, when a batch fails or times out, when the file was extracted again with other bytes, and when the worker has no job.
   - Pages whose batch failed or ran out of time get the same notes as today. Pages without a text layer that weren't read make the file `failed`, as today; images not reached are skipped with a note, and the file is still `ready`.
   - Each batch writes its pages' text when it finishes (`save_ocr_text` per batch), so a page is readable as soon as its batch is done.
   - The file stays `processing` until its last batch is done. Then the file becomes `ready`, and `text_sha256` is computed once over all pages, as today. [T080](T080-archive-duplicate-hiding.md) still compares ready files only.
   - A batch retried after a crash rewrites only its own pages.
   - Extracting the file again marks its queued batches `failed` ("superseded") before queuing new ones. A failed batch marks the file's queued batches `failed` with the same error.
3. **Pending pages.** Record which pages still wait for OCR, as Q3 decides, so `read_file` and [T086](T086-outline-tool.md)'s file outline can list them without guessing. `FileReader.pending_ocr` (`store/reader.py`) reads them from the payloads of the file's queued and running `ocr` jobs. A `processing` file whose only active jobs are `ocr` jobs can be read in part.
4. **Partial reads.** When a file is `processing` but its extraction is done (its text pages are stored), `read_file` doesn't wait for OCR:
   - It returns the requested pages at once. Pages with text are shown as usual.
   - Pages still waiting are listed on one line in the chunk, for example `_Pages 7, 9: OCR still running — read this file again later for their text._`, never silently missing.
   - For pending embedded images, the line names the page: `_Page 4: image text still being read._`
   - The footer of the last chunk ([T085](T085-token-budgeted-chunks.md)) says which pages are still being read and gives the call to read them again: ``End of file, but pages 7, 9 are still being read: read them again later with `read_file(..., pages="7-9")`.`` A ZIP's listing names its files still in OCR with their calls.
   - [T086](T086-outline-tool.md)'s `outline` shows the same: a course lists the file as `processing (2 pages still waiting for OCR)`, and the file outline lists its readable pages, the pending ones on one line (`- Pages 7, 9: _(OCR pending)_`) and the call to outline it again.

   A file whose extraction hasn't finished still gets `still_processing` ([T085](T085-token-budgeted-chunks.md) makes that message actionable). `view_page` renders a pending page from the original as today, and search covers the text read so far.
5. **Measure.** Rerun [T102](T102-concurrency-load-test.md) and [T083](T083-reading-benchmark.md). Add the before/after table to the PR (queue wait by job kind, first-time read p50 and p95, `still_processing` count, time until all files are ready), and update the recorded results.

## Acceptance criteria

- [x] The migration adds `jobs.priority` with values set for queued rows, and upgrades and downgrades cleanly (migration test). `test_migration_0017_sets_the_priority_of_existing_jobs` downgrades to 0016, adds jobs of each kind, upgrades (`ocr` 2, `render` 1, `extract` 0), and downgrades again, checking that the column is gone.
- [x] An extract job queued behind a long OCR file is claimed before the remaining OCR batches of that file (test). `test_an_extract_job_runs_before_the_remaining_ocr_batches`.
- [x] With jobs of every kind queued, the claim order is extract, then render, then OCR (Q5), and within one priority by `run_after`, then `id` (test). `test_jobs_are_claimed_by_priority_then_age`; `test_a_due_ocr_batch_is_claimed_before_a_later_extract` checks that a job not yet due is not claimed first.
- [x] A scanned file with 12 pages to OCR is split into batches of at most `OCR_BATCH_SIZE`, and each batch's text is readable when it finishes (test). `test_ocr_runs_in_batches_whose_pages_can_be_read_when_each_is_done` (5, 5 and 2 pages); `test_ocr_batches_hold_five_pages_or_images_each` and `test_ocr_batches_read_pages_first_and_keep_a_page_s_images_together` (unit).
- [x] A partial read of a file with OCR pending returns the pages with text at once and lists the pending pages in the agreed wording (test). This is checked for a scanned PDF and for a file with a pending embedded image. `test_a_scanned_pdf_is_read_in_part_while_ocr_runs`, `test_a_pending_embedded_image_is_named_by_its_page` and `test_a_zip_with_ocr_pending_names_its_files_to_read_again`.
- [x] After the last batch, the file is `ready`, `text_sha256` equals the value the old single-job OCR gives for the same file, and [T080](T080-archive-duplicate-hiding.md) duplicate hiding and search tests pass unchanged (test). `test_ocr_runs_in_batches_whose_pages_can_be_read_when_each_is_done` checks the fingerprint of the whole text; the duplicate and search tests are unchanged and pass.
- [x] The per-file OCR time limit still holds across batches, and a timed-out batch gives today's notes and statuses (test). `test_a_batch_with_no_time_left_fails_its_pages_and_the_file`, `test_images_of_a_batch_with_no_time_left_are_skipped_and_the_file_is_ready`, `test_ocr_child_with_no_time_left_starts_no_process`; the existing timeout tests pass unchanged. A file's batches share one OCR child, which a timed-out or failed batch stops: `test_a_file_s_batches_share_the_worker_s_ocr_child`, `test_ocr_process_keeps_one_child_per_file_across_its_batches`, `test_ocr_process_closes_the_child_of_a_batch_that_timed_out`, `test_ocr_process_sends_a_kept_child_only_the_documents_it_lacks` and `test_run_calls_on_idle_only_when_no_job_is_due`.
- [x] Still one worker; no new container or size change (review). No deployment file changes.
- [ ] The PR has the before/after table from [T102](T102-concurrency-load-test.md) and [T083](T083-reading-benchmark.md) against the baseline, and the recorded results are updated. Coverage stays 100%. The [T083](T083-reading-benchmark.md) part is done (see Results); the [T102](T102-concurrency-load-test.md) part waits for T102.

## Results

The reading benchmark ([T083](T083-reading-benchmark.md), fixture mode) on `main` (a362b41) and on this branch, run on the same machine. The benchmark's reader now follows the "Not complete yet" footer and reads the pending pages again, so a partial read still counts as one complete read. Coverage stays 100% for every file, with no errors. The recorded results are in [reading-benchmark.md](../engineering/reading-benchmark.md).

| File | First call (s), main / branch | Time to the full text (s), main / branch | Calls, main / branch |
|---|---|---|---|
| `lecture_scanned.pdf` | 18.2 to 28.9 / 3.4 to 6.7 | 18.2 to 28.9 / 19.0 to 35.7 | 1 / 3 |
| `c_lecture11.pdf` | 9.8 to 19.3 / 1.5 to 3.0 | 9.8 to 19.3 / 9.0 to 20.1 | 1 / 2 |
| `lecture_builds.pdf` | 12.4 to 15.7 / 1.1 to 1.4 | 13.1 to 16.6 / 9.4 to 14.7 | 2 / 3 |

Ranges are over three runs each; the machine was shared, so times vary by up to 2 times between runs. The first read of a file with OCR is 5 to 10 times faster because it no longer waits for OCR. The time until the whole text is read is about the same: each batch starts a new OCR process, and the reader makes one more call per pending batch. That call reads the pending pages' chunk again, so lecture PDFs with embedded images cost more tokens: 2,068 instead of 1,454 for the 40-page `lecture_builds.pdf`. Files without OCR are unchanged.

## Blockers

The baseline report ([T102](T102-concurrency-load-test.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Batch size? | Answered | 5 items (pages or images) per OCR job, a constant `OCR_BATCH_SIZE`; T102 can tune it (owner). (2026-12-21) |
| Q2 | Time limit per batch and per file? | Answered | Each batch gets the time left of the file's 5-minute total, tracked in the batch payload (`deadline_at` set when the first batch is queued, counted only while a batch of the file is running). A batch that would start with no time left fails its pages as today (owner). (2026-12-21) Implemented as `ocr_seconds_left` in each payload rather than a timestamp: it starts at 300, and each finished batch takes the seconds it ran off the file's queued batches, so only running time counts (coordinator). (2026-12-21) |
| Q3 | How are pending pages recorded? | Answered | Derived from queued and running `ocr` jobs of the file (their payloads list the pages and images), so no new column is needed (owner). (2026-12-21) |
| Q4 | Priority of `render` against `ocr`? | Answered | Download and extract before OCR before rendering (owner). A `view_page` call waits at most one OCR batch. (2026-12-21) Refined by Q5. |
| Q5 | With `render` after `ocr`, a `view_page` call would wait for all queued OCR batches, not one. Which order keeps the Q4 bound? | Answered | `extract` 0, `render` 1, `ocr` 2. Every `render` job is queued by a waiting `view_page` call, so rendering before OCR keeps that wait to at most the one OCR batch already running (coordinator). (2026-12-21) |
