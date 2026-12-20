---
id: T091
title: get_attendance_warnings tool
status: In Review
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: "https://github.com/pierreofficial/mcp-giu/pull/204"
issue: 189
---

# T091: get_attendance_warnings tool

**Related:** [P11](../prd/P11-student-portal.md) (R6, user story 2), [D16](../tdr/D16-portal-access.md) (decisions 5, 6)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: freshness](../engineering/design-system.md#freshness)  
**Depends on:** [T088](T088-portal-client.md)

## What

`get_attendance_warnings` returns each course with an attendance warning and its level.

## Why

A level 3 warning means the student is dropped from the course. Students need to see warnings early, and today they must open the portal to find them ([P11](../prd/P11-student-portal.md) user story 2).

## How

1. Read `/GIUb/EXTStudent/ClassAttendance_ViewStudentAttendance_b.aspx`.
2. Parse table `DG_AbsenceReport` (SettingsTitle, Code, Name, AbsenceLevel). A missing table when the page has no "no warnings" text raises `layout_changed`.
3. Return one line per course: code, name and level with its meaning (1 = first warning, 2 = second warning, 3 = dropped from the course, more than 25% absence), worded as decided in Q2. With no rows, say "no attendance warnings".
4. Add a note that the portal updates within about an hour of the teacher's entry.
5. Cache per user with the TTL from Q3; `refresh: true`.
6. Synthetic fixtures (no warnings, levels 1–3); isolation suite; tool lists.

## Acceptance criteria

- [x] Fixtures with no warnings and with levels 1, 2 and 3 return the right lines and meanings (test).
- [x] The SettingsTitle is shown as decided in Q1 (test).
- [x] A changed layout returns `layout_changed` (test).
- [x] Cache and `refresh: true` work as for CMS pages (test); the isolation suite covers the tool.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is `SettingsTitle`? Suggested: the season or semester label; shown once as a heading when it's the same for every row. Checked when the fixtures are written. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. A read-only live check found the same season label (with a year) on every row. |
| Q2 | How much does the tool explain? Suggested: only the level meanings above and "check with your faculty"; no advice beyond what the portal says. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
| Q3 | Cache TTL? Suggested: 30 minutes. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
