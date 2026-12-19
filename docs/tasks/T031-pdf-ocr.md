---
id: T031
title: OCR for scanned PDF pages
status: In Progress
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T030]
pr: ""
issue: 32
---

# T031: OCR for scanned PDF pages

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T030](T030-pdf-text-extraction.md)

## What

Worker `ocr` handler: OCR PDF pages with no text layer using `rapidocr-onnxruntime`, store the text with `ocr = true`. Large embedded images on pages that do have a text layer are handled in [T074](T074-embedded-image-ocr.md).

## Why

Scanned PDFs are in scope ([P04](../prd/P04-file-reading.md)); OCR runs only in the worker.

## How

1. Render the page to an image with PyMuPDF and run `rapidocr-onnxruntime` with English models only (Q1). Arabic OCR is out of scope for now.
2. Store the text in `file_pages` with `ocr = true`.
3. Stop OCR that runs longer than 5 minutes for one file (Q2).
4. Test with a generated scanned-style PDF.

## Acceptance criteria

- [ ] A generated scanned PDF returns its text (test).
- [ ] OCR'd pages are marked `ocr = true`.
- [ ] OCR running past 5 minutes for a file is stopped and the job is marked failed with a clear error (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Must OCR handle Arabic text? `rapidocr-onnxruntime`'s default models cover Chinese and English; Arabic needs other models. | Answered | English only for now. Arabic may be added later. (2026-12-19) |
| Q2 | What is the OCR timeout per file? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | 5 minutes per file. (2026-12-19) |
