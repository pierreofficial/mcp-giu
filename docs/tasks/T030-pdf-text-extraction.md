---
id: T030
title: PDF text extraction
status: In Progress
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: ""
issue: 31
---

# T030: PDF text extraction

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow), [testing: fixtures](../engineering/testing.md#fixtures)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker `extract` handler for PDFs: text per page with PyMuPDF into `file_pages`, the `has_images` flag, and marking pages with no text layer for OCR.

## Why

Text first is cheap, searchable and exact ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Use `pymupdf` to read each page's text and detect images.
2. Pages with no text layer queue an `ocr` job ([T031](T031-pdf-ocr.md)).
3. Set `files.status` and `page_count`.
4. Tests use small generated PDFs.

## Acceptance criteria

- [ ] A generated text PDF yields one `file_pages` row per page with its text.
- [ ] Pages with images are flagged.
- [ ] A page with no text layer queues an OCR job.

## Blockers

None.

## Open questions

None.
