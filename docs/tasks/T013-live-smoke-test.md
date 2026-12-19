---
id: T013
title: Opt-in live smoke test
status: In Review
milestone: M1
related_prds: [P01]
related_decisions: [D01]
depends_on: [T012]
pr: "https://github.com/pierreofficial/mcp-giu/pull/102"
issue: 14
---

# T013: Opt-in live smoke test

**Related:** [P01](../prd/P01-product-overview.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [testing: live smoke test](../engineering/testing.md#live-smoke-test)  
**Depends on:** [T012](T012-list-courses-current.md)

## What

Add a live smoke test that runs only when `GIU_LIVE=1`, using the developer's own account, and checks structure (not content).

## Why

Parsers are tested on synthetic fixtures; a small live test catches CMS changes early without storing real data.

## How

1. Mark live tests so they are skipped unless `GIU_LIVE=1`; never run them in CI.
2. Start with `list_courses`; later tasks add their own live checks.
3. Assert structure only (for example "at least one course"); never write responses to disk.
4. Follow the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md).

## Acceptance criteria

- [x] Without `GIU_LIVE=1` the live tests are skipped. Evidence: `pytest tests/live -rs` gives `1 skipped` with `live CMS test: set GIU_LIVE=1 to run it`; `test_live_tests_are_skipped_without_giu_live` and `test_live_tests_never_run_in_ci` (skipped even with `GIU_LIVE=1` when `CI` is set, so the CI jobs report it as skipped).
- [x] With it, the test passes against the real CMS. Evidence: on 2026-12-20, `GIU_LIVE=1` with the developer's account (one login) gave `1 passed in 4.89s` for `test_list_courses_returns_the_current_courses`, which checks the heading, table header and each row's shape against `cms.giu-uni.de`.
- [x] No response is written to disk or printed. Evidence: the test keeps responses in memory and asserts with hand-written, structure-only messages; `tests/live/conftest.py` drops captured stdout, stderr and logs from live reports, withholds exception details other than assertion messages, and refuses `-s` and live logging. `test_nothing_a_live_test_saw_reaches_the_output` runs fake live tests that print, log and raise CMS content under `-rA -l --tb=long -vv` and finds none of it in the output; `test_live_tests_refuse_uncaptured_output` and `test_missing_credentials_are_named_without_values` cover the rest. After the live run with `-rA`, the output held no CMS content and `git status` showed no new files.

## Blockers

None.

## Open questions

None.
