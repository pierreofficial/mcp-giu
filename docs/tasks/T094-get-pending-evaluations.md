---
id: T094
title: get_pending_evaluations tool
status: In Review
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: "https://github.com/pierreofficial/mcp-giu/pull/205"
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

- [x] The fixtures return the pending staff and courses, "nothing pending", and "not open now" (tests). Evidence: `tests/unit/test_pending_evaluations_tool.py` (`test_lists_pending_staff_and_courses`, `test_nothing_pending`, `test_both_pages_closed_is_not_open_now_with_the_reason`, `test_one_page_closed_still_lists_the_other`); fixtures in `tests/fixtures/portal/evaluations/` mirror the live pages (seen 2026-12-21, open), with fake names.
- [x] No request other than the two GETs is sent, and a submit is blocked (test). Evidence: `test_lists_pending_staff_and_courses` checks the requests are the session bootstrap and the two GETs; `test_opening_or_submitting_an_evaluation_is_blocked`; the `fake_portal` fixture checks every request against the allow-list.
- [x] A changed layout returns `layout_changed` (test); the isolation suite covers the tool. Evidence: `test_a_changed_staff_page_is_layout_changed`, `test_a_changed_page_is_a_layout_changed_error`; `test_pending_evaluations_are_read_from_the_callers_own_portal` in `tests/integration/test_isolation.py`.

Notes: the dropdowns are assumed to drop an entry once it is evaluated; this was not checked live (it needs a submission) and is an open item in [cms-reference](../engineering/cms-reference.md#open-items). A result with a closed page is not cached ([D16](../tdr/D16-portal-access.md) decision 6).

## Blockers

None. This task is built on the [T088](T088-portal-client.md) branch, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are staff names returned? Suggested: yes; they are the student's own teachers, as on the CMS course pages. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Yes: the tool returns the staff names. |
| Q2 | Cache TTL? Suggested: 15 minutes, so a student who just finished an evaluation sees it soon. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. 15 minutes. |
