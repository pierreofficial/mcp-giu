---
id: T090
title: get_my_schedule tool
status: Blocked
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: ""
issue: 188
---

# T090: get_my_schedule tool

**Related:** [P11](../prd/P11-student-portal.md) (R5, user story 1), [D16](../tdr/D16-portal-access.md) (decisions 5, 6)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: freshness](../engineering/design-system.md#freshness), [testing: fixtures](../engineering/testing.md#fixtures)  
**Depends on:** [T088](T088-portal-client.md)

## What

`get_my_schedule(day?)` returns the student's weekly timetable from the portal, or one day of it.

## Why

"What do I have tomorrow?" is one of the most common student questions, and the CMS can't answer it ([P11](../prd/P11-student-portal.md) user story 1).

## How

1. Read `/GIUb/EXTStudent/GroupSchedule_m.aspx` with the portal client.
2. Parse the grid: 6 days (Saturday to Thursday) by 7 periods, cells `ContentPlaceHolder1_lblR{day}C{period}`. A cell is "Free" or holds the course, room, group and session type (Lecture, Lab or Tutorial). A missing grid raises `layout_changed`.
3. Without `day`, return the whole week as one table per day, leaving out free periods. With `day`, return that day only, as decided in Q2. Friday, or a day with no classes, says so in one line.
4. Show period numbers and times as decided in Q1.
5. Cache per user with the TTL from Q3 and support `refresh: true`.
6. Write synthetic fixtures with fake courses (`CSEN 000`, fake rooms and groups) and add the tool to the isolation suite ([T050](T050-isolation-test-suite.md)).
7. Add the tool to the tool lists (README, architecture, design-system).

## Acceptance criteria

- [ ] The week fixture returns every non-free period with course, room, group and type, by day (test).
- [ ] `day="tomorrow"` with a fixed clock in Cairo time returns the right day; Friday returns "no classes on Friday" (test).
- [ ] An empty grid says the timetable is empty, and a changed layout returns `layout_changed` (test).
- [ ] A second call within the TTL sends no portal request; `refresh: true` does (test).
- [ ] The isolation suite covers `get_my_schedule`.

## Blockers

[T088](T088-portal-client.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does the page show period times, or only numbers? Suggested: show what the page shows; if only numbers, show "period N" and leave times out rather than guess them. Checked when the fixtures are written. | Open | |
| Q2 | Which `day` values? Suggested: `today`, `tomorrow`, and weekday names in English and Arabic, in Cairo time. | Open | |
| Q3 | Cache TTL? Suggested: 6 hours (timetables change rarely mid-semester). | Open | |
