---
id: T161
title: CI tests finish well before the time limit
status: In Progress
milestone: M7
related_prds: [P01]
related_decisions: [D03]
depends_on: [T005]
pr: ""
issue: 388
---

# T161: CI tests finish well before the time limit

**Related:** [P01](../prd/P01-product-overview.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [testing: ci](../engineering/testing.md#ci)  
**Depends on:** [T005](T005-ci-pipeline.md)

## What

The required check `Tests with Postgres` runs the same tests in about half the time, so a slow runner no longer comes close to its 15-minute limit.

## Why

CI cancels the job after 15 minutes ([T005](T005-ci-pipeline.md)). Recent runs took from 10m21s to 14m20s. One slower runner would cancel a healthy PR, and on `main` that also stops the image from being published.

Owner request (2026-12-27): fix all the known problems.

## How

1. In `.github/workflows/ci.yml`, split the job into three parts that run at the same time: the two benchmarks, `tests/unit` with the next slowest file (`test_reextract.py`), and everything else. Each part has its own runner and its own Postgres, so the tests that measure time never share a machine with another part.
2. "Everything else" is `tests` without the files the other parts name, so a new test file always runs.
3. Keep the name `Tests with Postgres` on a small final job that always runs and passes only if every part passed. The ruleset on `main` and the `publish` job need that job, so neither changes.
4. Update [testing](../engineering/testing.md#ci).

`pytest-xdist` was not used: it is a new dependency, needs a database per worker, and would run other tests next to the ones that measure time.

## Acceptance criteria

- [ ] The parts together run exactly the tests that one `pytest` run collects, each once, with the same passed and skipped counts as `main`.
- [ ] A new test file runs without changing the workflow.
- [ ] `Tests with Postgres` reports on every PR and fails if any part fails, is cancelled or is skipped; `publish` still needs it.
- [ ] On at least three real runs, `Tests with Postgres` is done in under about 8 minutes.
- [ ] The workflow still uses no artifacts and no Actions cache, pins its actions by SHA, and has no new permissions.
- [ ] The docs that describe the job say so.

## Blockers

None.

## Open questions

None.
