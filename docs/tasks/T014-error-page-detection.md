---
id: T014
title: CMS error-page detection
status: Blocked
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

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The live CMS (checked 2026-12-19) serves one generic HTTP 200 error page: "An error has occurred" in `div.text-danger` and the .NET exception in `div#lasterror2`. A missing `.aspx` file shows "The file '...' does not exist.", but a course page with an unknown course ID shows the same page with an unhandled exception and no "does not exist" text. Should every generic error page raise not found, or only the "does not exist" variant (and what do the others raise)? | Open | |
