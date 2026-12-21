---
id: T097
title: get_course_grades tool
status: In Review
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T093]
pr: "https://github.com/pierreofficial/mcp-giu/pull/212"
issue: 195
---

# T097: get_course_grades tool

**Related:** [P11](../prd/P11-student-portal.md) (R9, R14, user story 7), [D16](../tdr/D16-portal-access.md) (decisions 6, 7, read-only postbacks)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: course arguments](../engineering/design-system.md#course-arguments)  
**Depends on:** [T096](T096-portal-postback-rule.md), [T093](T093-get-midterm-results.md)

## What

`get_course_grades(course)` returns the student's quiz and assignment grades for one course, when grade access is on.

## Why

"What did I get in quiz 2?" is the grade question students ask most, and it needs the course dropdown on `CheckGrade_m.aspx` ([P11](../prd/P11-student-portal.md) user story 7).

## How

1. Check grade access first ([T093](T093-get-midterm-results.md)); without it, return its message and send nothing.
2. Read `CheckGrade_m.aspx`, match `course` to one dropdown option with the usual course-argument rules (`ambiguous` and `not_found` as for CMS tools), and select it with `smCrsLst` ([T096](T096-portal-postback-rule.md)).
3. Parse the grade table recorded in the supervised check and return one line per item with its grade, as decided in Q1.
4. Cache per user and course, only while grade access is on, with the [T093](T093-get-midterm-results.md) TTL; `refresh: true`.
5. Synthetic fixtures; isolation suite; tool lists.

## Acceptance criteria

- [x] With grade access off, no request is sent (test).
- [x] A course matches one option and returns its items and grades from the fixture; an unknown or ambiguous course returns `not_found` or `ambiguous` (tests).
- [x] The only POST sent is the allowed `smCrsLst` selection (test).
- [x] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

None. [T096](T096-portal-postback-rule.md) (merged in [#211](https://github.com/pierreofficial/mcp-giu/pull/211)) and [T093](T093-get-midterm-results.md) are done, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which columns does the grade table have (item, grade, out of, weight)? Suggested: answered by the supervised check in [T096](T096-portal-postback-rule.md); return every column the page shows. | Answered (coordinator for the owner, 2026-12-21) | Every column the page shows, in its order: Quiz/Assignment, Element Name, Grade (as shown, for example `8.5 / 10`) and Prof./Lecturer/TA, from the layout recorded in [T096](T096-portal-postback-rule.md) ([cms-reference](../engineering/cms-reference.md#detail-pages-structure-only)). Only the header row was seen live, so rows are assumed to be four cells; built and tested on synthetic pages, no new live requests. |
| Q2 | Is `course` optional, returning all courses? Suggested: no; all courses would be one postback per course. The tool description points to `get_midterm_results` for an overview. | Answered (coordinator for the owner, 2026-12-21) | As suggested: `course` is required and matched like other course arguments (case-insensitive, partial; `ambiguous` when several match, `not_found` otherwise, both listing the courses offered); the description points to `get_midterm_results`. Grades stay behind grade access, off by default. |
