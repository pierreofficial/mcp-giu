---
id: T094
title: get_pending_evaluations tool
status: In Progress
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: ""
issue: 192
---

# T094: get_pending_evaluations tool

**Related:** [P11](../prd/P11-student-portal.md) (R10, user story 5), [D16](../tdr/D16-portal-access.md) (decisions 4, 5)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T088](T088-portal-client.md)

## What

`get_pending_evaluations` lists the staff and course evaluations the student still has to do. It never submits an evaluation.

## Why

The portal locks the transcript until all staff evaluations are done, and students often don't know why ([P11](../prd/P11-student-portal.md) user story 5).

## How

1. Read `/GIUb/EXTStudent/EvaluateStaff_m.aspx` and `/GIUb/EXTStudent/EvaluateCourse_m.aspx` with GET only. Their submit buttons stay blocked by the deny list ([T089](T089-portal-allow-list.md)).
2. Parse the pending lists. A closed page ("service closed") is reported as "evaluations are not open now".
3. Return the pending staff and courses, and say that the transcript stays locked until the staff evaluations are done. With nothing pending, say so.
4. Cache per user with the TTL from Q2; `refresh: true`.
5. Synthetic fixtures (none pending, some pending, closed); isolation suite; tool lists.

## Acceptance criteria

- [ ] The fixtures return the pending staff and courses, "nothing pending", and "not open now" (tests).
- [ ] No request other than the two GETs is sent, and a submit is blocked (test).
- [ ] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

None. This task is built on the [T088](T088-portal-client.md) branch, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are staff names returned? Suggested: yes; they are the student's own teachers, as on the CMS course pages. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Yes: the tool returns the staff names. |
| Q2 | Cache TTL? Suggested: 15 minutes, so a student who just finished an evaluation sees it soon. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. 15 minutes. |
