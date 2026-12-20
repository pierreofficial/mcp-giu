---
id: T039
title: read_file tool
status: In Progress
milestone: M4
related_prds: [P04]
related_decisions: [D06, D07]
depends_on: [T029, T030, T032, T033, T034, T036, T035, T015]
pr: ""
issue: 40
---

# T039: read_file tool

**Related:** [P04](../prd/P04-file-reading.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [design-system: pages and slides](../engineering/design-system.md#pages-and-slides), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T029](T029-file-download-in-web.md), [T030](T030-pdf-text-extraction.md), [T032](T032-pptx-extraction.md), [T033](T033-docx-extraction.md), [T034](T034-xlsx-extraction.md), [T036](T036-zip-inner-files.md), [T035](T035-plain-text-and-image-files.md), [T015](T015-tool-output-helpers.md)

## What

Add `read_file(contentId or file URL, pages?/slides?, inner_path?)`: text with `Page n`/`Slide n` markers and a note on pages with images, chunked at about 20 pages with a next pointer; ZIP listing or inner file; videos as links only (MP4, MKV or WMV files under `/Uploads/`, never downloaded).

## Why

Reading course files is the core study use case ([P04](../prd/P04-file-reading.md)). The plan's example: a 200-page PDF returns about 20 pages and the next page to ask for.

## How

1. Resolve `contentId` from the student's own course page, then download if needed ([T029](T029-file-download-in-web.md)).
2. If extraction isn't finished, wait up to 20 seconds (Q1), then return `still_processing`.
3. Format with the output helpers; a video item returns its link (the item's `/Uploads/` video file URL, made absolute) and is never downloaded.
4. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] A PDF, a scanned PDF, a PPTX, a DOCX, an XLSX and a ZIP all return text (M4 milestone check).
- [ ] A 200-page PDF returns about 20 pages and a correct next pointer.
- [ ] A file not extracted within 20 seconds returns `still_processing` (fake clock test).
- [ ] A video item returns only its link and is not downloaded (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How long does `read_file` wait for the worker before returning `still_processing`? ([P04](../prd/P04-file-reading.md#open-questions)) | Answered | 20 seconds. (2026-12-19) |
