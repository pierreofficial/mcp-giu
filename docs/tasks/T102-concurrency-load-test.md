---
id: T102
title: Concurrency load test
status: In Review
milestone: M10
related_prds: [P10, P04, P08]
related_decisions: [D14, D15, D06, D09]
depends_on: [T083]
pr: "https://github.com/pierreofficial/mcp-giu/pull/239"
issue: 225
---

# T102: Concurrency load test

**Related:** [P10](../prd/P10-file-reading-quality.md) (R13, R14), [P04](../prd/P04-file-reading.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 1, [worker autoscale plan](../tdr/D14-compact-complete-file-reading.md#worker-autoscale-plan)), [D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)  
**Engineering:** [testing: load test](../engineering/testing.md#load-test), [testing: reading benchmark](../engineering/testing.md#reading-benchmark), [operations: rate limits](../engineering/operations.md#rate-limits), [architecture](../engineering/architecture.md)  
**Depends on:** [T083](T083-reading-benchmark.md) (its fixtures and results file)

## What

A repeatable script simulates about 20 students using the server at once, against a fake CMS (never the real one). The students mix cached reads and first-time file reads across different courses. It reports:

- response times (p50 and p95) for cached reads and for first-time reads;
- how long jobs wait in the worker queue;
- the time until every file is ready;
- the requests the 5 requests/s CMS cap made wait or refused;
- CPU and memory of the web and worker processes.

After it lands, it and [T083](T083-reading-benchmark.md) are run on current `main`, and the **baseline report** goes to the owner before any optimisation starts ([D14](../tdr/D14-compact-complete-file-reading.md) decision 1). Every optimisation PR reruns the same script.

## Why

- In production, one large request made many `read_file` calls answer `still_processing`: one long OCR job held the only worker.
- [T101](T101-worker-priority-chunked-ocr.md) changes job order and OCR batching, and [T084](T084-compact-page-text.md) to [T087](T087-mcp-prompts.md) change what each call returns.
- Their effect on many students at once can't be seen in the one-reader benchmark of T083.
- The owner asked to measure before and after every performance change and to get the results (owner, 2026-12-21).
- The numbers also decide whether the [worker autoscale plan](../tdr/D14-compact-complete-file-reading.md#worker-autoscale-plan) is worth its cost.

## How

1. **Fake CMS for many students.** Extend `FakeCms` (`tests/fake_cms.py`, today one fake user) to accept the fake users of the run (`fake.student01` to `fake.student20`).
   - Serve several fake courses whose file items are the T083 fixtures and their variants, so first-time reads need download, extraction and, for scanned files, OCR.
   - Add a configurable delay per CMS response and per NTLM login, with the values in Q2, so waits resemble the real CMS.
   - Every value stays fake; the CMS host is never contacted.
2. **Processes**, as in production ([D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)), on the developer's machine or in CI with the test Postgres:
   - one `web` process with the fake CMS mounted;
   - one `worker` process (`mcp-giu worker`, no CMS access, [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md));
   - the load driver in a third process.

   The global cap stays at its real value (`GLOBAL_REQUESTS_PER_SECOND = 5`, `GLOBAL_MAX_WAIT_SECONDS = 2`, [T059](T059-global-cms-cap.md)), and so do the per-user limit and `EXTRACTION_WAIT_SECONDS = 20`.
3. **Scenario** (sizes in Q1). About 20 simulated students connect as MCP clients over Streamable HTTP and act at once, with a fixed random seed so runs are comparable:
   - each opens their courses (`list_courses`, `get_course`);
   - some read files already in the shared cache (cached reads);
   - others read files not downloaded yet (first-time reads), including scanned PDFs and Office files;
   - students share some courses, so the shared cache ([D06](../tdr/D06-shared-file-cache-access-rule.md)) is exercised;
   - each reader follows footers until "End of file", and retries `still_processing` after the wait it is told.
4. **Measurements:**
   - per tool call: latency, split into cached reads, first-time reads and other calls, as p50, p95 and max;
   - `still_processing` answers: their count and the time until the file was readable;
   - worker queue: for each job, the time from queued to claimed (wait) and from claimed to done (run), by job kind, from the `jobs` table;
   - time from the start until every file read in the run is `ready`;
   - CMS cap: requests that waited for the global cap and how long, and requests refused (`global_rate_limited`), plus per-user `rate_limited` refusals;
   - CPU and memory (peak and average) of the `web` and `worker` processes, sampled each second (for example with `psutil`). In a container they come from its stats where the operator can read them.
5. **Output:** a Markdown table with the code commit, date, machine, scenario size and seed, written to the results file shared with T083 (Q1 there) with `--write`. It prints numbers only, never file text or course names.
6. **Baseline report.** After this task and T083 are merged:
   - run both on current `main` and commit the results;
   - send the owner a short report: the key numbers in plain words, and what each planned optimisation is expected to move.

   [T101](T101-worker-priority-chunked-ocr.md) and [T084](T084-compact-page-text.md) don't start before it.
7. Document the command and how to read the numbers in [testing: load test](../engineering/testing.md#load-test).
8. Add a small CI test that runs the scenario with 3 students and checks that it completes and writes every field, with no time thresholds.

## Acceptance criteria

- [x] The script runs about 20 concurrent students against the fake CMS. A test checks that no request leaves the machine: the CMS host is never resolved or contacted.
- [x] It reports p50 and p95 latency for cached and first-time reads, worker queue wait and run time by job kind, time until all files are ready, CMS cap waits and refusals, and web and worker CPU and memory (command run, output in the PR).
- [x] Runs are repeatable: the same seed and scenario give the same calls in the same order (test on the 3-student run).
- [x] The output has no file text, title, course name or credential (test).
- [x] The results are committed with commit, date, machine, scenario and seed.
- [x] [testing](../engineering/testing.md#load-test) documents the command.
- [ ] Baseline report: both T083 and T102 were run on current `main`, the results are committed, and the owner received the report before the first optimisation PR (link in this task's PR or issue).
- [x] CI stays green with the small run.

## Blockers

[T083](T083-reading-benchmark.md) (its fixtures and results file).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Scenario size? | Answered | 20 students, 4 courses of 18 files each, every student reading 3 files (half already cached, half first-time, including 2 scanned PDFs per course), over about 5 minutes (owner). (2026-12-21) |
| Q2 | Fake CMS delays? | Answered | 0.3 s per CMS response and 2.3 s per fresh NTLM login, the measured values in [D11](../tdr/D11-hosting-region-and-provider.md) (owner). (2026-12-21) |
| Q3 | Where does the script live? | Answered | `tests/benchmark/load.py`, next to the T083 script, run with `uv run python tests/benchmark/load.py` (owner). (2026-12-21) |
| Q4 | Should the full 20-student run be in CI? | Answered | No. CI runs the 3-student check; the full run is manual for each optimisation PR, because CI machine times vary (owner). (2026-12-21) |
