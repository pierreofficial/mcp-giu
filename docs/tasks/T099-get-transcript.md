---
id: T099
title: get_transcript tool
status: In Review
milestone: M12
related_prds: [P11]
related_decisions: [D16]
depends_on: [T096, T093, T094]
pr: "https://github.com/pierreofficial/mcp-giu/pull/213"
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
3. Otherwise select the year with `stdYrLst` ([T096](T096-portal-postback-rule.md)) as decided in Q1, and parse the courses, grades and GPA. The supervised check only saw the locked page, so the parser follows the fake portal's placeholder layout and reports anything else as `layout_changed` (see the open item below).
4. Cache per user and year, only while grade access is on; `refresh: true`.
5. Synthetic fixtures (locked, one year, several years); isolation suite; tool lists.

## Acceptance criteria

- [x] With grade access off, no request is sent (test).
- [x] A locked transcript returns the pending evaluations and no POST is sent (test).
- [x] A year returns its courses, grades and GPA from the fixture (test).
- [x] The only POST sent is the allowed `stdYrLst` selection (test).
- [x] A changed layout returns `layout_changed` (test); the isolation suite covers the tool.

## Implementation

- **Parser** ([`parsers/transcript.py`](../../src/giu_cms_mcp/parsers/transcript.py)): the study years are the dropdown's options without the empty-value placeholder; each label must be `YYYY-YYYY` (consecutive years). `year` accepts `2024-2025`, `2024/2025` or `2024-25`. The result page must show the chosen year selected and `table#ContentPlaceHolder1_transcriptGrid` with the headers **Course**, **Grade** and **Credit Hours** (found by text, each once); credit hours are a number or empty, an empty grade is shown as "not published yet". Every `... GPA: <number>` in a `ContentPlaceHolder1_*` label is shown; a GPA without a number, like any other difference, is `layout_changed`.
- **Tool** ([`tools/transcript.py`](../../src/giu_cms_mcp/tools/transcript.py)): grade access first; one GET and one POST (the `stdYrLst` selection); a year not offered is `not_found` listing the years, with nothing posted; no study years at all is a normal result. Locked: the reply says the transcript unlocks once the staff evaluations are done and lists them from `get_pending_evaluations`' reader (or points to that tool if they can't be read); nothing is posted or cached. Results are cached per user and year (`grades:transcript:<year>`, `latest` for the default) for 30 minutes, so turning grade access off deletes them.
- **Fake portal:** `FakeStudyYear.gpa` adds a placeholder `span#ContentPlaceHolder1_gpaLbl` ("Cumulative GPA: ...").

## Open items

- **Live re-check of the unlocked transcript.** The owner's transcript was locked during the supervised check (staff evaluations pending), so the result layout, the GPA label and whether the GPA is on every year's page were never seen. Once the dropdown is enabled, check one year live (one GET and one selection, structure only, HTML kept outside the repository) and update the parser, the fake portal and [cms-reference](../engineering/cms-reference.md#student-portal-transcript-transcript_maspx). Until then a real page that differs from the placeholder returns `layout_changed`.

## Blockers

None: [T096](T096-portal-postback-rule.md), [T093](T093-get-midterm-results.md) and [T094](T094-get-pending-evaluations.md) are done, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which year by default? Suggested: the latest year in the dropdown; `year` picks another. No "all years" mode, since each year is one more postback. | Answered (coordinator for the owner, 2026-12-21) | As suggested: the latest year (by its `YYYY-YYYY` label); `year` picks another; no "all years" mode. Behind grade access, like every grade tool. |
| Q2 | Is the cumulative GPA on every year's page or only some? Suggested: answered by the supervised check in [T096](T096-portal-postback-rule.md); show it whenever the page shows it. | Answered (coordinator for the owner, 2026-12-21) | Show every GPA the page shows. The supervised check couldn't confirm where the GPA is (the transcript was locked); that stays in the live re-check above. |
