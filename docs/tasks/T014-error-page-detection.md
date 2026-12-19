---
id: T014
title: CMS error-page detection
status: In Progress
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T008]
pr: ""
issue: 15
---

# T014: CMS error-page detection

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: error page detection](../engineering/cms-reference.md#error-page-detection)  
**Depends on:** [T008](T008-cms-ntlm-client.md)

## What

Detect the CMS's "does not exist" page (served with HTTP 200) and raise a not-found error instead of parsing it.

## Why

Missing pages must be reported as not found, not as empty results (plan section 4c).

## How

1. Implement the check described in [cms-reference](../engineering/cms-reference.md#error-page-detection) in the `cms` module.
2. Run it on every HTML response before any parser.
3. Add a synthetic `does_not_exist` fixture and a test.

## Acceptance criteria

- [ ] The synthetic "does not exist" page raises not found (test).
- [ ] A normal page passes through unchanged (test).

## Blockers

None.

## Open questions

None.
