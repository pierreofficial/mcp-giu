---
id: T031
title: OCR for scanned PDF pages
status: Blocked
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T030]
pr: ""
---

# T031: OCR for scanned PDF pages

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T030](T030-pdf-text-extraction.md)

## What

Worker `ocr` handler: OCR PDF pages with no text layer using `rapidocr-onnxruntime`, store the text with `ocr = true`.

## Why

Scanned PDFs are in scope ([P04](../prd/P04-file-reading.md)); OCR runs only in the worker.

## How

1. Render the page to an image with PyMuPDF and run `rapidocr-onnxruntime` with the language models decided in Q1.
2. Store the text in `file_pages` with `ocr = true`.
3. Apply the per-file timeout decided in Q2.
4. Test with a generated scanned-style PDF.

## Acceptance criteria

- [ ] A generated scanned PDF returns its text (test).
- [ ] OCR'd pages are marked `ocr = true`.
- [ ] A timeout marks the job failed with a clear error.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Must OCR handle Arabic text? `rapidocr-onnxruntime`'s default models cover Chinese and English; Arabic needs other models. | Open | |
| Q2 | What is the OCR timeout per file? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Open | |
