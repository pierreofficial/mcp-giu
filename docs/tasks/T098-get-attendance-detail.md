---
id: T098
title: get_attendance_detail tool
status: In Review
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T091]
pr: "https://github.com/pierreofficial/mcp-giu/pull/214"
issue: 196
---

# T098: get_attendance_detail tool

**Related:** [P11](../prd/P11-student-portal.md) (R14, user story 7), [D16](../tdr/D16-portal-access.md) (decision 6, read-only postbacks)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: course arguments](../engineering/design-system.md#course-arguments)  
**Depends on:** [T096](T096-portal-postback-rule.md), [T091](T091-get-attendance-warnings.md)

## What

`get_attendance_detail(course)` returns the student's attendance for each session of one course.

## Why

"How many sessions did I miss in MATH 000?" needs the course dropdown on the attendance page; the warnings alone don't say how close a student is to the next level ([P11](../prd/P11-student-portal.md) user story 7).

## How

1. Read `ClassAttendance_ViewStudentAttendance_b.aspx`, match `course` to one `DDL_Courses` option, and select it ([T096](T096-portal-postback-rule.md)).
2. Parse the session table recorded in the supervised check: date, session type and attended or absent.
3. Return the sessions and a count of absences by session type, plus the course's warning level if any ([T091](T091-get-attendance-warnings.md)).
4. Cache per user and course with the [T091](T091-get-attendance-warnings.md) TTL; `refresh: true`.
5. Synthetic fixtures; isolation suite; tool lists.

## Acceptance criteria

- [x] A course returns its sessions and absence counts from the fixture; unknown or ambiguous courses return `not_found` or `ambiguous` (tests).
- [x] The only POST sent is the allowed `DDL_Courses` selection (test).
- [x] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

None. [T096](T096-portal-postback-rule.md) (the D16 postback rule) and [T091](T091-get-attendance-warnings.md) are done, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Is attendance detail behind grade access? Suggested: no; it is attendance, like the warnings, and on by default. | Answered | No: it is attendance, like the warnings, and on by default (coordinator, on the owner's behalf, 2026-12-21). |
| Q2 | Does the tool compute the absence percentage? Suggested: only if the page shows the total number of sessions; never guessed. | Answered | Only if the page shows the total number of sessions; never guessed (coordinator, 2026-12-21). The recorded layout lists only the sessions held so far, so the tool gives counts and no percentage, and says why. |
