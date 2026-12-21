---
id: T100
title: get_previous_semester_grades tool
status: In Review
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T093]
pr: "https://github.com/pierreofficial/mcp-giu/pull/215"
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

- [x] With grade access off, no request is sent (test).
- [x] A season (and course) returns its grades from the fixture; unknown seasons or courses return `not_found`, ambiguous ones `ambiguous` (tests).
- [x] Only the two allowed chained postbacks are sent, in order (test).
- [x] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

None. [T096](T096-portal-postback-rule.md) (merged in [#211](https://github.com/pierreofficial/mcp-giu/pull/211)) and [T093](T093-get-midterm-results.md) are done, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does the second dropdown pick a course, or something else? Suggested: answered by the supervised check in [T096](T096-portal-postback-rule.md); the tool's arguments follow it. | Answered (coordinator for the owner, 2026-12-21) | A course, as [T096](T096-portal-postback-rule.md) recorded (`ctl00$ContentPlaceHolder1$smCrsLst`), so the arguments are `season` and an optional `course`. Without `course` the tool chooses only the season (GET and one postback) and lists that season's courses and midterm percentages; with it, it chooses both (GET and two postbacks) and returns the course's grade table, read with [T097](T097-get-course-grades.md)'s parser. Grades stay behind grade access, off by default. |
| Q2 | How is `season` written? Suggested: as the dropdown shows it, matched like course names (case-insensitive, partial match, `ambiguous` when several match). | Answered (coordinator for the owner, 2026-12-21) | As suggested, for both `season` and `course`: as the dropdown shows them, case-insensitive; the whole text, then (for courses) the code and the name, then part of the text. Matching runs on the page's options before anything is posted; no match is `not_found` and several are `ambiguous`, both listing the options. |

## Open items

- **The course step was not verified live.** [T096](T096-portal-postback-rule.md)'s supervised check saw only seasons without courses, so the page after the course postback is assumed to show the same grade table as `CheckGrade_m.aspx`, which is what the fake portal serves. T100 was built and tested on synthetic pages only, with no new live requests (coordinator, 2026-12-21). If the real page differs, the tool returns `layout_changed` rather than guessing; check it in the next supervised check with a season that has courses.
