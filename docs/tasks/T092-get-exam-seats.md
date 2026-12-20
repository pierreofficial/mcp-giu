---
id: T092
title: get_exam_seats tool
status: In Review
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: "https://github.com/pierreofficial/mcp-giu/pull/203"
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

- [x] The fixture with several exams returns them sorted, with every column (test). Evidence: `tests/unit/test_exam_seats_tool.py::test_several_exams_are_one_sorted_table_with_every_column` (four exams of three types, out of order in the HTML, one table sorted by date then start time; dates as portal text plus ISO date) and `tests/unit/parsers/test_exam_seats.py`.
- [x] The empty fixture returns the "not published yet" message (test). Evidence: `test_no_published_seats_says_so_and_points_to_the_cms`; the fixture is the header-only table seen live on 2026-12-21.
- [x] A changed layout returns `layout_changed` (test). Evidence: `test_a_changed_page_is_layout_changed`, and the parser tests for a missing table, a renamed, missing or repeated column and a short row.
- [x] Cache and `refresh: true` work (test); the isolation suite covers the tool. Evidence: `test_the_result_is_cached_for_an_hour_and_refresh_reads_again`, `test_errors_are_not_cached`, and `tests/integration/test_isolation.py::test_get_exam_seats_reads_only_the_callers_own_portal` (each student's own fake portal, shared Postgres cache, both orders).

## Notes

- Live check on 2026-12-21 (owner's account, two GETs): the service was open with no seats published. The page shows `Table2` with only its header row, so a missing `Table2` is always `layout_changed`. The headers read `Start Time` and `End Time`; the parser accepts those and `Start`/`End`. No data row has been seen yet, so the open-state fixtures are synthetic and the date parser only adds an ISO date when it is certain (see [cms-reference](../engineering/cms-reference.md#student-portal-exam-seats-viewexamseat_maspx)).

## Blockers

None. [T088](T088-portal-client.md) is merged and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are dates shown? Suggested: the portal's text, plus an ISO date when it parses, so the assistant can say "tomorrow". | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
| Q2 | Cache TTL? Suggested: 1 hour. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. |
