---
id: T013
title: Opt-in live smoke test
status: In Progress
milestone: M1
related_prds: [P01]
related_decisions: [D01]
depends_on: [T012]
pr: ""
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

- [ ] Without `GIU_LIVE=1` the live tests are skipped.
- [ ] With it, the test passes against the real CMS.
- [ ] No response is written to disk or printed.

## Blockers

None.

## Open questions

None.
