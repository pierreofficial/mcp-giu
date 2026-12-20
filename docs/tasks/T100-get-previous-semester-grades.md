---
id: T100
title: get_previous_semester_grades tool
status: Blocked
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T093]
pr: ""
issue: 198
---

# T100: get_previous_semester_grades tool

**Related:** [P11](../prd/P11-student-portal.md) (R9, R14, user story 7), [D16](../tdr/D16-portal-access.md) (decisions 6, 7, read-only postbacks)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: course arguments](../engineering/design-system.md#course-arguments)  
**Depends on:** [T096](T096-portal-postback-rule.md), [T093](T093-get-midterm-results.md)

## What

`get_previous_semester_grades(season, course?)` returns the student's grades from a past semester, when grade access is on.

## Why

Students check past grades when planning makeups or electives. The page needs two chained dropdowns (season, then course) on `CheckGradePreviousSemester_m.aspx` ([P11](../prd/P11-student-portal.md) user story 7).

## How

1. Check grade access first ([T093](T093-get-midterm-results.md)).
2. Read `CheckGradePreviousSemester_m.aspx`, select the season, then the course if the page needs it, using the two allowed chained postbacks ([T096](T096-portal-postback-rule.md)).
3. Parse the grade table recorded in the supervised check.
4. Cache per user, season and course, only while grade access is on; `refresh: true`.
5. Synthetic fixtures; isolation suite; tool lists.

## Acceptance criteria

- [ ] With grade access off, no request is sent (test).
- [ ] A season (and course) returns its grades from the fixture; unknown seasons or courses return `not_found`, ambiguous ones `ambiguous` (tests).
- [ ] Only the two allowed chained postbacks are sent, in order (test).
- [ ] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

[T096](T096-portal-postback-rule.md) (and so the D16 postback decision), [T093](T093-get-midterm-results.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does the second dropdown pick a course, or something else? Suggested: answered by the supervised check in [T096](T096-portal-postback-rule.md); the tool's arguments follow it. | Open | |
| Q2 | How is `season` written? Suggested: as the dropdown shows it, matched like course names (case-insensitive, partial match, `ambiguous` when several match). | Open | |
