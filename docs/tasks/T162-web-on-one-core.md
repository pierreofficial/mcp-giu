---
id: T162
title: Keep the web process on one CPU core
status: Done
milestone: M7
related_prds: []
related_decisions: [D15]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/393"
issue: 392
---

# T162: Keep the web process on one CPU core

**Related:** [D15](../tdr/D15-azure-container-apps-hosting.md), [T158](T158-wait-for-the-cms-cap.md)  
**Engineering:** [testing: load test](../engineering/testing.md#load-test)

> **Closed as won't do (2026-12-27).** On Azure machines the change made no clear difference, so it was not merged and `web` stays at 0.5 CPU. The status is `Done` because the task statuses have no "won't do"; issue #392 is closed as not planned.

## What

The web process would run all its threads on one CPU core, so that they don't pass Python's lock from core to core.

## Why

In load tests on a PC with Docker Desktop, 200 students within a minute kept the web process at its full half CPU, and one core halved their wait. If that were true in production, it would be a large gain for a few lines of code.

## How

1. Build the change and run the same load test on that PC and on GitHub's runners, which are Azure machines.
2. Compare it with fewer worker threads, a different thread switch interval, and 1 CPU instead of 0.5.
3. Merge it only if the gain is clear on the Azure machines.

## Measurement

`main` at `6def945` with [#384](https://github.com/pierreofficial/mcp-giu/pull/384) (one course list page instead of two), the production image, a real Postgres and a made-up CMS. 200 students arrive within a minute. Each cell is "as it is → one core". All 200 students finished in every run.

| Machine, CPU limit of `web` | Runs each | Total wait per student, median | p95 | Longest call | CPU time of `web` |
|---|---|---|---|---|---|
| PC with Docker Desktop, EPYC 7763, 0.5 | 2 | 91-96 → 45 s | 163-165 → 122 s | 136-141 → 40-41 s | 137-140 → 87-91 s |
| Runner, EPYC 7763, 0.5 | 3 | 44.5-44.6 → 44.4-44.7 s | 121-122 → 120-121 s | 40.1-40.3 → 40.2-40.4 s | 67 → 65 s |
| Runner, EPYC 9V74, 0.5 | 1 | 44.5 → 44.7 s | 121 → 120 s | 40.3 → 40.5 s | 53 → 52 s |
| Runner, Xeon 6975P-C, 0.5 | 2 | 44.5 → 44.5 s | 120-121 → 120-121 s | 40.3 → 40.3 s | 43-44 → 42 s |
| Runner, Xeon 6975P-C, 1 | 2 | 44.5-44.6 → 44.5-44.7 s | 121 → 121 s | 40.3 → 40.1-40.3 s | 46-47 → 43-47 s |
| Runner, EPYC 7763, 0.3 (stands in for a slower core) | 3 | 44.9-46.2 → 44.5-45.3 s | 121-122 → 121-123 s | 41.5-43.5 → 40.1-40.9 s | 70-71 → 64-65 s |
| Runner, EPYC 9V74, 0.3 | 1 | 44.8 → 44.7 s | 121 → 121 s | 41.0 → 41.5 s | 53 → 51 s |

- **The limit is the 5 requests a second we allow ourselves at the CMS**, not the CPU. That is why 1 CPU instead of 0.5 gave nothing either.
- **Docker Desktop is the reason for the first row.** The PC and three of the runners have the same CPU model, and the web process needed twice the CPU time on the PC. Other tests ran on the PC too.
- **50 students, 0.5 CPU, on a runner:** median 4.2 and 4.5 s as it is, 3.9 and 3.9 s with one core. No call failed or was refused. One student alone: 4.6 to 4.7 s either way.
- **2 worker threads instead of 8** were much worse: a median of 237 s, because requests to the CMS wait in the same threads (one run on a runner).
- **A different switch interval** (`sys.setswitchinterval`) gave no gain in a test of storing course pages only.
- **Fewer database transactions per course page** were this task's first idea. They were not built, because they save CPU time and the CPU is not the limit.

**Not verified:** production's own CPU (Xeon 8370C, which no runner had) and how Container Apps shares a core between containers.

## Acceptance criteria

- [x] The change is measured on Azure machines, and merged only if the gain is clear. Evidence: the measurement above; it was not merged.

## Blockers

None.

## Open questions

None. Look at this again only if production shows the web process at its CPU limit.
