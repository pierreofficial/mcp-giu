---
id: T099
title: get_transcript tool
status: Blocked
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T093, T094]
pr: ""
issue: 197
---

# T099: get_transcript tool

**Related:** [P11](../prd/P11-student-portal.md) (R9, R14, user stories 5 and 7), [D16](../tdr/D16-portal-access.md) (decisions 6, 7, read-only postbacks)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T096](T096-portal-postback-rule.md), [T093](T093-get-midterm-results.md), [T094](T094-get-pending-evaluations.md)

## What

`get_transcript(year?)` returns the student's transcript and GPA for one study year, when grade access is on.

## Why

"What's my GPA?" is a common question. The transcript is on `Transcript_m.aspx` behind a year dropdown, and it is locked until the student's staff evaluations are done ([P11](../prd/P11-student-portal.md) user stories 5 and 7).

## How

1. Check grade access first ([T093](T093-get-midterm-results.md)).
2. Read `Transcript_m.aspx`. If the year dropdown is disabled, return the pending evaluations from [T094](T094-get-pending-evaluations.md) and say the transcript unlocks when they are done.
3. Otherwise select the year with `stdYrLst` ([T096](T096-portal-postback-rule.md)) as decided in Q1, and parse the courses, grades and GPA recorded in the supervised check.
4. Cache per user and year, only while grade access is on; `refresh: true`.
5. Synthetic fixtures (locked, one year, several years); isolation suite; tool lists.

## Acceptance criteria

- [ ] With grade access off, no request is sent (test).
- [ ] A locked transcript returns the pending evaluations and no POST is sent (test).
- [ ] A year returns its courses, grades and GPA from the fixture (test).
- [ ] The only POST sent is the allowed `stdYrLst` selection (test).
- [ ] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Blockers

[T096](T096-portal-postback-rule.md) (and so the D16 postback decision), [T093](T093-get-midterm-results.md), [T094](T094-get-pending-evaluations.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which year by default? Suggested: the latest year in the dropdown; `year` picks another. No "all years" mode, since each year is one more postback. | Open | |
| Q2 | Is the cumulative GPA on every year's page or only some? Suggested: answered by the supervised check in [T096](T096-portal-postback-rule.md); show it whenever the page shows it. | Open | |
