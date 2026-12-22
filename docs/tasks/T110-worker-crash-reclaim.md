---
id: T110
title: Worker crash reclaim
status: In Progress
milestone: M7
related_prds: [P04]
related_decisions: [D09, D15]
depends_on: [T027, T101]
pr: ""
issue: 256
---

# T110: Worker crash reclaim

**Related:** [P04](../prd/P04-file-reading.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)  
**Engineering:** [data-model: jobs](../engineering/data-model.md#jobs), [operations: log events](../engineering/operations.md#log-events), [dev-setup: environment variables](../engineering/dev-setup.md#environment-variables)  
**Depends on:** [T027](T027-job-table-and-worker.md) (the job table and worker), [T101](T101-worker-priority-chunked-ocr.md) (job priority and OCR batches)

## What

A job left `running` by a worker that crashed, was killed or was stopped by a deploy no longer stays `running` forever:

- **Lease:** while a worker runs a job, it renews the job's lease (`jobs.heartbeat_at`) every `JOB_LEASE_SECONDS / 6` seconds.
- **Reclaim:** a `running` job whose lease is older than `JOB_LEASE_SECONDS` goes back to `queued`, so a worker runs it again.
- **Cap:** a job already claimed `JOB_MAX_ATTEMPTS` times is marked `failed` instead, with a clear error. For `extract` and `ocr` jobs its file becomes `failed` too, so the student's `read_file` reports the failure instead of "still processing".
- The worker reclaims at startup and every 60 seconds. A job whose worker is alive keeps a fresh lease and is never reclaimed, however long it runs.

## Why

[T027](T027-job-table-and-worker.md) Q3 left reclaiming "a job left `running` by a crashed worker" as a follow-up, and the [data model](../engineering/data-model.md#jobs) still says such a job "is not reclaimed yet". In production ([D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)) this happens on every deploy that lands while a job runs: Container Apps stops the old worker revision with a grace period shorter than an OCR batch (up to 5 minutes, [T101](T101-worker-priority-chunked-ocr.md)), and a container restart after a crash or an out-of-memory kill has the same effect. The job stays `running`, its file stays `processing`, and [P04](../prd/P04-file-reading.md)'s `read_file` answers `still_processing` for that file forever. The worker has no CMS credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)), and running a job again only re-reads the stored bytes, so a reclaimed job is safe to run again.

## How

1. **Migration `0018`.** Add `jobs.heartbeat_at` (timestamptz, null): when the worker that holds the job last renewed its lease. Add a partial index `jobs_running_idx` on (`heartbeat_at`) where `status = 'running'` for the reclaim scan. The downgrade drops both. Mirror the column in the `jobs` table of `store/jobs.py`.
2. **Lease (Q1).** `claim_job` sets `heartbeat_at = now()` with `locked_at`. While `run_one` runs a handler, a daemon thread renews it every `JOB_LEASE_SECONDS / 6` seconds (30 s by default) with `renew_job_lease`: an `UPDATE` that only matches the row while it is still `running`, held by this worker and claimed by this claim (`attempts` unchanged). A renewal that matches nothing logs `job_lease_lost` and stops renewing; the handler is not interrupted (out of scope). The thread stops when the handler returns or raises.
3. **Claim token.** `finish_job` also matches `attempts`, so a worker whose job was reclaimed can't mark the new claim `done` or `failed`. Its result is dropped, as when the row is no longer `running` today.
4. **Reclaim.** `reclaim_stale_jobs(engine, lease_seconds, max_attempts)` runs in one transaction:
   - It selects `running` jobs whose `coalesce(heartbeat_at, locked_at)` is older than the lease, with `FOR UPDATE SKIP LOCKED`, and checks the same condition again in each `UPDATE`. A row being renewed or claimed is skipped and seen on the next run, so two workers never reclaim, or claim, the same job twice. Rows claimed before this task have no `heartbeat_at` and use `locked_at`.
   - A job with fewer than `JOB_MAX_ATTEMPTS` claims goes back to `queued` with `run_after = now()`, and `locked_at`, `locked_by` and `heartbeat_at` cleared. It keeps its priority, so it is claimed in the usual order.
   - A job with `JOB_MAX_ATTEMPTS` claims or more is marked `failed` with the error "The worker stopped N times while reading this file, so it was not tried again." (N is `JOB_MAX_ATTEMPTS`; Q3). For an `extract` or `ocr` job, its file becomes `failed` with the same error and the file's queued `ocr` batches are failed with it, as a failing OCR batch does today (`fail_file`, [T101](T101-worker-priority-chunked-ocr.md)). A `render` job is only marked `failed`: `view_page` already reports a failed render.
   - It logs `jobs_reclaimed` and `jobs_abandoned` with the job ID and kind (no file names or payloads).
5. **When it runs (Q2).** The worker loop runs the reclaim on its first iteration (startup) and then every 60 seconds, like the retention sweep. A failing reclaim is logged (`job_reclaim_failed`) and the loop goes on.
6. **Settings (Q2).** The worker reads `JOB_LEASE_SECONDS` (default 180) and `JOB_MAX_ATTEMPTS` (default 3, counting the first claim) from the environment. A value that isn't a positive integer stops the worker at startup. Defaults are well above the longest renewal gap: the in-process extract (PyMuPDF) can hold the GIL during a long call, so the lease is six renewal intervals; OCR and LibreOffice run in child processes and don't block the renewal.
7. **Out of scope:** retrying a job whose handler failed (T027 Q3's no-retry rule stays), stopping a handler whose lease was lost, handing jobs back on SIGTERM, and deleting old job rows.
8. **Docs.** Update the [data model](../engineering/data-model.md#jobs) (`heartbeat_at`, reclaim), [operations](../engineering/operations.md#log-events) (the new log events) and the [dev-setup](../engineering/dev-setup.md#environment-variables) environment variables table.

## Acceptance criteria

- [ ] Migration `0018` adds `jobs.heartbeat_at` and `jobs_running_idx`, and its downgrade removes them (test).
- [ ] A job whose worker crashed (lease expired) is reclaimed, claimed again by another worker and completes `done` (test).
- [ ] A crashed job already claimed `JOB_MAX_ATTEMPTS` times becomes `failed` with the error; for `extract` and `ocr` its file becomes `failed` and the file's queued OCR batches fail; a `render` job's file is unchanged (tests).
- [ ] A `running` job with a fresh lease is not reclaimed, and a running handler renews its lease past the lease time (tests).
- [ ] Concurrent reclaims and claims never claim or reclaim the same job twice (test).
- [ ] After a reclaim, the old worker can't renew the lease or finish the job (test).
- [ ] The worker reclaims at startup and every 60 seconds, and a failing reclaim doesn't stop the loop (tests).
- [ ] `JOB_LEASE_SECONDS` and `JOB_MAX_ATTEMPTS` default to 180 and 3 and reject non-positive values (tests).
- [ ] The data model, operations and dev-setup docs describe the lease, the reclaim, the settings and the log events.
- [ ] Lint, format, type checks and the test suite pass, with coverage unchanged.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Design: a heartbeat lease renewed while a job runs, or a fixed timeout on `locked_at` set above the longest job? Proposed: a lease, so a long OCR batch or render is never reclaimed while its worker is alive, and a crashed job is found within minutes. | Answered | As proposed: a heartbeat lease (coordinator, 2026-12-22). |
| Q2 | Defaults and settings? Proposed: lease 180 s renewed every 30 s (lease / 6); reclaim at worker startup, then every 60 s; at most 3 claims per job; settings `JOB_LEASE_SECONDS` and `JOB_MAX_ATTEMPTS`. | Answered | As proposed (coordinator, 2026-12-22). |
| Q3 | What happens after the last attempt? Proposed: the job is `failed`; for `extract` and `ocr` the file and its queued OCR batches fail too, as a failing OCR batch does; `render` fails the job only. Error: "The worker stopped 3 times while reading this file, so it was not tried again." | Answered | As proposed; the count follows `JOB_MAX_ATTEMPTS` (coordinator, 2026-12-22). |
| Q4 | Tracking: milestone and labels? Proposed: M7 (production hardening), `area:files`, `type:infra`. | Answered | As proposed (coordinator, 2026-12-22). |
