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

1. Add a migration for `jobs` as in [data-model](../engineering/data-model.md#jobs).
2. Worker entry point in the same image: claim, run, record status and a non-sensitive error, count attempts.
3. The worker loads no credential settings and does not import the CMS client.
4. Handlers (`extract`, `ocr`, `render`) are registered by later tasks.

## Acceptance criteria

- [ ] Two workers never claim the same job (test).
- [ ] A failing handler marks the job `failed` with a non-sensitive error (test).
- [ ] A test proves the worker module doesn't import the CMS client or credential settings.

## Blockers

None.

## Open questions

None.
