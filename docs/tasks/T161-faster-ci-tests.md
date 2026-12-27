---
id: T161
title: CI tests finish well before the time limit
status: In Review
milestone: M7
related_prds: [P01]
related_decisions: [D03]
depends_on: [T005]
pr: "https://github.com/pierreofficial/mcp-giu/pull/390"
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

- [x] The parts together run exactly the tests that one `pytest` run collects, each once, with the same passed and skipped counts as `main`: run [52088760262](https://github.com/pierreofficial/mcp-giu/actions/runs/52088760262) (three attempts) passed 3,538 and skipped 33 each time, and every test file had the same results as in `main` run [52080460385](https://github.com/pierreofficial/mcp-giu/actions/runs/52080460385).
- [x] A new test file runs without changing the workflow: a temporary one ran in "everything else" (run [52087759013](https://github.com/pierreofficial/mcp-giu/actions/runs/52087759013)).
- [x] `Tests with Postgres` reports on every PR and fails if any part fails, is cancelled or is skipped; `publish` still needs it: it failed when a part failed (run [52087759013](https://github.com/pierreofficial/mcp-giu/actions/runs/52087759013)) and when the parts were cancelled (run [52087665588](https://github.com/pierreofficial/mcp-giu/actions/runs/52087665588)). A skipped part was not seen on a run; the job passes only on the result `success`.
- [x] On at least three real runs, `Tests with Postgres` is done in under about 8 minutes: 5m49s, 5m37s and 5m31s after the first part started (run [52088760262](https://github.com/pierreofficial/mcp-giu/actions/runs/52088760262), attempts 1 to 3).
- [x] The workflow still uses no artifacts and no Actions cache, pins its actions by SHA, and has no new permissions.
- [x] The docs that describe the job say so.

## Blockers

None.

## Open questions

None.
