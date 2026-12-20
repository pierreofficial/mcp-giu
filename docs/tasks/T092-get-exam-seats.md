---
id: T092
title: get_exam_seats tool
status: In Progress
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: ""
issue: 190
---

# T092: get_exam_seats tool

**Related:** [P11](../prd/P11-student-portal.md) (R7, user story 3, Q4), [D16](../tdr/D16-portal-access.md) (decisions 5, 6)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: freshness](../engineering/design-system.md#freshness)  
**Depends on:** [T088](T088-portal-client.md)

## What

`get_exam_seats` returns each published exam with its day, date, start, end, hall, seat and exam type.

## Why

"Where is my exam tomorrow?" is asked by every student in every exam period ([P11](../prd/P11-student-portal.md) user story 3).

## How

1. Read `/GIUb/EXTStudent/ViewExamSeat_m.aspx`.
2. Parse `Table2` (Course Name - Season, Exam Day, Date, Start, End, Hall, Seat, Exam Type). A missing table when the page isn't empty raises `layout_changed`.
3. Return the exams sorted by date and start time, as one table. Show dates as decided in Q1.
4. When the table is empty, say that no seats are published yet, and that the full exam timetable is announced on the CMS ([P11](../prd/P11-student-portal.md) Q4).
5. Cache per user with the TTL from Q2; `refresh: true`.
6. Synthetic fixtures (empty, several exams of different types); isolation suite; tool lists.

## Acceptance criteria

- [ ] The fixture with several exams returns them sorted, with every column (test).
- [ ] The empty fixture returns the "not published yet" message (test).
- [ ] A changed layout returns `layout_changed` (test).
- [ ] Cache and `refresh: true` work (test); the isolation suite covers the tool.

## Blockers

None. [T088](T088-portal-client.md) is in review (its branch is this task's base) and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are dates shown? Suggested: the portal's text, plus an ISO date when it parses, so the assistant can say "tomorrow". | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
| Q2 | Cache TTL? Suggested: 1 hour. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
