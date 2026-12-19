---
id: T031
title: OCR for scanned PDF pages
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T030]
pr: "https://github.com/pierreofficial/mcp-giu/pull/110"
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

- [x] A generated scanned PDF returns its text (test). Evidence: `test_scanned_pages_return_their_text` in `tests/unit/test_extract_ocr.py` and `test_ocr_job_fills_in_the_scanned_pages` in `tests/integration/test_extract_job.py` (the `ocr` job fills in both scanned pages of a generated three-page PDF and the file becomes `ready`).
- [x] OCR'd pages are marked `ocr = true`. Evidence: `test_ocr_job_fills_in_the_scanned_pages` checks `ocr` is true on the two scanned pages and false on the typed page.
- [x] OCR running past 5 minutes for a file is stopped and the job is marked failed with a clear error (test). Evidence: `test_ocr_past_the_time_limit_is_stopped` in `tests/integration/test_extract_job.py` (with the limit lowered, the job and the file are `failed` with "OCR took longer than the 5-minute limit for one file and was stopped.") and `test_child_running_past_the_limit_is_stopped` in `tests/unit/test_worker_ocr.py`. The limit is `OCR_TIMEOUT_SECONDS = 300` in `src/giu_cms_mcp/worker/ocr.py`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Must OCR handle Arabic text? `rapidocr-onnxruntime`'s default models cover Chinese and English; Arabic needs other models. | Answered | English only for now. Arabic may be added later. (2026-12-19) |
| Q2 | What is the OCR timeout per file? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | 5 minutes per file. (2026-12-19) |
