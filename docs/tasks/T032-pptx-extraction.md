---
id: T032
title: PowerPoint text extraction
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: "https://github.com/pierreofficial/mcp-giu/pull/116"
issue: 33
---

# T032: PowerPoint text extraction

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker `extract` handler for PPTX: per slide (`Slide n`), title, text boxes, tables and speaker notes, with `has_images`.

## Why

Slides are the most common lecture format; their text never needs LibreOffice ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Use `python-pptx` to read each slide in order.
2. Tables become Markdown tables.
3. Test with small generated PPTX files.

## Acceptance criteria

- [x] A generated PPTX yields one row per slide with title, text, table and notes. Evidence: `test_one_page_per_slide_with_title_text_table_and_notes` (unit) and `test_pptx_yields_one_page_row_per_slide` (integration, one `file_pages` row per slide).
- [x] Slides with pictures are flagged. Evidence: `test_slides_with_pictures_are_flagged` (unit, including a picture inside a group) and `test_pptx_yields_one_page_row_per_slide` (integration, `has_images`).

## Blockers

None.

## Open questions

None.
