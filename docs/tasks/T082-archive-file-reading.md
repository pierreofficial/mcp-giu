---
id: T082
title: Reading and viewing archive files
status: In Review
milestone: M9
related_prds: [P09, P04]
related_decisions: [D13, D12]
depends_on: [T081, T039, T040, T037, T038]
pr: "https://github.com/pierreofficial/mcp-giu/pull/176"
issue: 83
---

# T082: Reading and viewing archive files

**Related:** [P09](../prd/P09-student-archive.md) (R6, R7), [P04](../prd/P04-file-reading.md), [D13](../tdr/D13-student-archive-import.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [design-system: student archive hits](../engineering/design-system.md#student-archive-hits), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T081](T081-search-archive-tool.md), [T039](T039-read-file-tool.md), [T040](T040-view-page-tool.md), [T037](T037-pdf-page-rendering.md), [T038](T038-pptx-slide-rendering.md)

## What

After a `search_archive` hit, the AI can read more of that archive file or look at one page, in the way decided in Q1, and the output keeps the "student archive, may be outdated" label.

## Why

A hit is a short snippet. To use a past exam, the AI may need the whole question or the page with a diagram ([P09](../prd/P09-student-archive.md) user stories 1 and 3). The agreed design decides the search tool and the label (R6, R7) but not how an archive file is read after a hit.

## How

1. Let the AI read and view archive files as decided in Q1.
2. Apply the same visibility rule as `search_archive` ([T081](T081-search-archive-tool.md) Q1), and treat hidden duplicates ([T080](T080-archive-duplicate-hiding.md)) as not found.
3. Reuse `read_file` chunking and page markers ([T039](T039-read-file-tool.md)) and on-demand page rendering ([T040](T040-view-page-tool.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)).
4. Start the output with the label "student archive, may be outdated" and the year or semester (R7).
5. Test with synthetic archive files.

## Acceptance criteria

- [x] After a hit, the AI reads the archive file's pages in chunks, and the output starts with the archive label and year or semester (test).
- [x] Viewing a page of an archive PDF returns a PNG rendered on demand (test).
- [x] A file the student may not see ([T081](T081-search-archive-tool.md) Q1), or a hidden duplicate, returns `not_found` (test, and an isolation test).

## Blockers

None. The questions it waited for were answered on 2026-12-19.

## Open questions

This is similar to [T039](T039-read-file-tool.md) and [T040](T040-view-page-tool.md). The difference is the source: archive files have no CMS `contentId` and no access record.

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Can the AI read a whole archive file or view a page after a hit, and how? Suggested: yes. `read_file` and `view_page` accept an `archiveId` (shown in each `search_archive` hit) instead of `contentId`, with the same chunking, page markers and on-demand rendering. | Answered | Approved as suggested (owner, 2026-12-19): yes. `read_file` and `view_page` accept an `archiveId` (shown in each `search_archive` hit) instead of `contentId`, with the same chunking, page markers and on-demand rendering. |
