---
id: T027
title: Job table and worker process
status: In Progress
milestone: M4
related_prds: [P04]
related_decisions: [D05, D09]
depends_on: [T004, T002]
pr: ""
issue: 28
---

# T027: Job table and worker process

**Related:** [P04](../prd/P04-file-reading.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [data-model: jobs](../engineering/data-model.md#jobs), [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T004](T004-database-access-and-migrations.md), [T002](T002-docker-image.md)

## What

Add the `jobs` table and the `worker` process: a loop that claims jobs with `SELECT ... FOR UPDATE SKIP LOCKED`, runs a handler by `kind`, and records `done` or `failed`.

## Why

OCR and rendering must never block a tool call, and the worker must never hold credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).

## How

1. Add a migration for `jobs` as in [data-model](../engineering/data-model.md#jobs), without the foreign key to `files`: [T028](T028-file-store-tables.md) adds it (Q1).
2. Worker entry point in the same image: claim, run, record status and a non-sensitive error, count attempts. A failed job is not retried automatically (Q3).
3. The worker loads no credential settings and does not import the CMS client.
4. Handlers (`extract`, `ocr`, `render`) are registered by later tasks.
5. Add a `worker` service to docker compose that gets `DATABASE_URL` only; the worker refuses to start if a `GIU_*` variable is set (Q2).

## Acceptance criteria

- [ ] Two workers never claim the same job (test).
- [ ] A failing handler marks the job `failed` with a non-sensitive error (test).
- [ ] A test proves the worker module doesn't import the CMS client or credential settings.
- [ ] The worker refuses to start when a `GIU_*` variable is set (test), and the compose `worker` service gets `DATABASE_URL` only.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | [data-model](../engineering/data-model.md#jobs) gives `jobs.file_id` a foreign key to `files`, but `files` is added by [T028](T028-file-store-tables.md), which doesn't depend on this task, and this task's migration comes first (`0002`, T028 is `0003`). Proposed: `0002` creates `file_id bigint NOT NULL` without the foreign key, and T028's migration adds the foreign key once `files` exists. | Answered | As proposed: `0002` has no foreign key; T028's `0003` adds it (2026-12-19). |
| Q2 | [T028](T028-file-store-tables.md) adds the volume "for both `web` and `worker`" in docker compose, but there is no `worker` service yet and [dev-setup](../engineering/dev-setup.md#docker-compose) says not to run the worker from `app` (it would inherit the CMS credentials). Proposed: this task adds a `worker` compose service that runs `mcp-giu worker` with `DATABASE_URL` only, and the worker refuses to start if a `GIU_*` variable is set ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). | Answered | As proposed: a `worker` compose service with `DATABASE_URL` only, and the worker refuses `GIU_*` variables (2026-12-19). |
| Q3 | Retries: the table has `attempts` and `run_after`, but no doc gives a retry policy. Proposed: a failing handler marks the job `failed` at once (no automatic retry); `attempts` counts claims; the worker claims only jobs whose `run_after` has passed. Reclaiming a job left `running` by a crashed worker is a follow-up, not part of this task. | Answered | As proposed: no automatic retry; `attempts` counts claims; only jobs whose `run_after` has passed are claimed; reclaiming stuck jobs is a follow-up (2026-12-19). |
