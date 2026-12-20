---
id: T019
title: Course argument resolution
status: In Review
milestone: M2
related_prds: [P02]
related_decisions: []
depends_on: [T016]
pr: "https://github.com/pierreofficial/mcp-giu/pull/118"
issue: 20
---

# T019: Course argument resolution

**Related:** [P02](../prd/P02-courses-and-content.md)  
**Engineering:** [design-system: course arguments](../engineering/design-system.md#course-arguments), [errors](../engineering/design-system.md#errors)  
**Depends on:** [T016](T016-all-courses-previous-seasons.md)

## What

Resolve the `course` argument used by several tools from a code (`CSEN 401`), a partial name or an ID, within a season.

## Why

The plan says course arguments accept a code, a partial name or an ID. Several tools share this.

## How

1. Match by ID, then exact code, then exact name, then partial name, case-insensitive, against the student's course list.
2. When several courses match, return all candidates with their IDs (the `ambiguous` error) and pick none, so the AI asks the student (Q1).
3. When no season is given and the course exists in several seasons, or only in previous seasons, use the latest season that has it and say in the output which season was chosen (Q2).
4. No match returns `not_found` with a hint to call `list_courses`.

## Acceptance criteria

- [x] Code, partial name and ID each resolve (tests). `test_id_code_and_partial_name_resolve_to_the_same_course` resolves 13 forms of one course: the ID as a number and as text; the code with different spacing, case, hyphens and full-width characters; partial names; and the code's digits. `test_resolve_course_reads_the_all_courses_page_once` does the same through the fake CMS with one request. `test_a_whole_name_wins_over_a_longer_name_that_contains_it` covers a whole name that also appears inside a longer one.
- [x] No match returns `not_found`. `test_no_match_is_not_found_with_a_hint` checks for the `list_courses(season="all")` hint. The unknown-season, invalid-argument and dropped-only tests cover the other `not_found` cases.
- [x] Several matches return all candidates with their IDs and pick none (test). `test_several_courses_are_ambiguous_and_none_is_picked` checks the full `ambiguous` table of 8 candidates with courseId and seasonId. Two more tests cover a shared partial code, and one code with two courseIds in a season.
- [x] A course found in several seasons resolves to the latest one, and the output names that season (test). `test_a_course_in_several_seasons_resolves_to_the_latest_and_says_so` and `test_a_course_only_in_a_previous_season_says_which_season` check the `note`. `test_a_given_season_is_used_without_a_note` checks that an explicit season adds no note. In all, `tests/unit/test_course_arg.py` has 47 passing tests. A read-only live check (5 seasons, 37 courses, 34 active) resolved each active course to itself by ID and by code (34 of 34), and by full name with its season given (34 of 34). Without a season, 30 of 34 full names resolved. The other 4 were names contained in a longer course name, which the exact-name step added after the check now resolves.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | When a partial name matches several courses, should the tool return the list of candidates (the proposed `ambiguous` error) instead of picking one? | Answered | Yes. Return all candidates and let the AI ask the student. (2026-12-19) |
| Q2 | When no season is given and a course matches only in previous seasons, or in several seasons, should the tool use the most recent season or return the candidates? ([P02](../prd/P02-courses-and-content.md#open-questions)) | Answered | Use the latest season and say in the output which season was chosen. (2026-12-19) |
