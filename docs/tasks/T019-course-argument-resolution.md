---
id: T019
title: Course argument resolution
status: Blocked
milestone: M2
related_prds: [P02]
related_decisions: []
depends_on: [T016]
pr: ""
---

# T019: Course argument resolution

**Related:** [P02](../prd/P02-courses-and-content.md)  
**Engineering:** [design-system: errors](../engineering/design-system.md#errors)  
**Depends on:** [T016](T016-all-courses-previous-seasons.md)

## What

Resolve the `course` argument used by several tools from a code (`CSEN 401`), a partial name or an ID, within a season.

## Why

The plan says course arguments accept a code, a partial name or an ID. Several tools share this.

## How

1. Match by ID, then exact code, then partial name, case-insensitive, against the student's course list.
2. Handle several matches as decided in Q1.
3. No match returns `not_found` with a hint to call `list_courses`.

## Acceptance criteria

- [ ] Code, partial name and ID each resolve (tests).
- [ ] No match returns `not_found`.
- [ ] Several matches behave as decided in Q1 (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | When a partial name matches several courses, should the tool return the list of candidates (the proposed `ambiguous` error) instead of picking one? | Open | |
| Q2 | When no season is given and a course matches only in previous seasons, or in several seasons, should the tool use the most recent season or return the candidates? ([P02](../prd/P02-courses-and-content.md#open-questions)) | Open | |
