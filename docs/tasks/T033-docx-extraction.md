---
id: T033
title: Word text extraction
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: ""
issue: 34
---

# T033: Word text extraction

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker `extract` handler for DOCX: headings, paragraphs and tables in document order.

## Why

Lab manuals and assignments are often Word files ([P04](../prd/P04-file-reading.md)).

## How

1. Use `python-docx`, keep document order, render tables as Markdown.
2. Record embedded images so `view_page` can return them.
3. Test with a small generated DOCX.

## Acceptance criteria

- [ ] A generated DOCX returns headings, paragraphs and a table in order.
- [ ] Embedded images are recorded.

## Blockers

None.

## Open questions

None.
