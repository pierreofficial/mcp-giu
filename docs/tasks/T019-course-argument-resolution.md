---
id: T019
title: Course argument resolution
status: In Progress
milestone: M2
related_prds: [P02]
related_decisions: []
depends_on: [T016]
pr: ""
issue: 20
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
2. When several courses match, return all candidates with their IDs (the `ambiguous` error) and pick none, so the AI asks the student (Q1).
3. When no season is given and the course exists in several seasons, or only in previous seasons, use the latest season that has it and say in the output which season was chosen (Q2).
4. No match returns `not_found` with a hint to call `list_courses`.

## Acceptance criteria

- [ ] Code, partial name and ID each resolve (tests).
- [ ] No match returns `not_found`.
- [ ] Several matches return all candidates with their IDs and pick none (test).
- [ ] A course found in several seasons resolves to the latest one, and the output names that season (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | When a partial name matches several courses, should the tool return the list of candidates (the proposed `ambiguous` error) instead of picking one? | Answered | Yes. Return all candidates and let the AI ask the student. (2026-12-19) |
| Q2 | When no season is given and a course matches only in previous seasons, or in several seasons, should the tool use the most recent season or return the candidates? ([P02](../prd/P02-courses-and-content.md#open-questions)) | Answered | Use the latest season and say in the output which season was chosen. (2026-12-19) |
