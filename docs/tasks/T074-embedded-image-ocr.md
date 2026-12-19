---
id: T074
title: OCR for large embedded images
status: Blocked
milestone: M4
related_prds: [P04, P05]
related_decisions: [D07, D09]
depends_on: [T031, T032, T033]
pr: ""
issue: 75
---

# T074: OCR for large embedded images

**Related:** [P04](../prd/P04-file-reading.md) (R15), [P05](../prd/P05-search-and-sync.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow), [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: pages and slides](../engineering/design-system.md#pages-and-slides)  
**Depends on:** [T031](T031-pdf-ocr.md), [T032](T032-pptx-extraction.md), [T033](T033-docx-extraction.md)

## What

Run OCR on **large embedded images** in PDF pages that do have a text layer, in PPTX slides and in DOCX files (for example a screenshot of code or a table pasted as an image), so their text appears in `read_file` output and is searchable. [T031](T031-pdf-ocr.md) still handles PDF pages with no text layer.

## Why

The owner decided on 2026-12-19 that text inside large images must be readable and searchable, not only text on scanned pages ([P04](../prd/P04-file-reading.md) R15, [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)). Before, OCR ran only on PDF pages with no text layer. Search covers stored file text ([P05](../prd/P05-search-and-sync.md)).

## How

1. During extraction ([T030](T030-pdf-text-extraction.md), [T032](T032-pptx-extraction.md), [T033](T033-docx-extraction.md)), find embedded images that meet the size threshold decided in Q1 and queue them for OCR in the worker ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
2. Skip PDF pages with no text layer: [T031](T031-pdf-ocr.md) already OCRs the whole page.
3. Run `rapidocr-onnxruntime` with English models only, as in [T031](T031-pdf-ocr.md).
4. Share the existing 5-minute OCR budget per file with [T031](T031-pdf-ocr.md), in the order decided in Q3.
5. Store and show the image text in the format and place decided in Q2, so `read_file` returns it and the full-text index ([T043](T043-full-text-index.md)) covers it.
6. Test with generated PDF, PPTX and DOCX files that contain an image of rendered fake text, plus a small image below the threshold.

## Acceptance criteria

- [ ] A generated PDF page with a text layer and a large image of text returns the image text in `read_file`, in the Q2 format (test).
- [ ] The same works for a generated PPTX slide and a generated DOCX file (tests).
- [ ] An image below the Q1 threshold is not OCR'd (test).
- [ ] The image text is found by the full-text index after extraction (test).
- [ ] OCR for one file, pages and images together, stops at 5 minutes, following the Q3 order (test).
- [ ] OCR runs only in the worker; no CMS request is made.

## Blockers

None.

## Open questions

The owner described the difference from [T031](T031-pdf-ocr.md) on 2026-12-19: T031 OCRs pages with no text layer; this task OCRs large images on pages and in documents that do have text.

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which embedded images count as "large"? Suggested: an image that covers at least about 25% of the page or slide area, or is at least 300×300 px. DOCX has no fixed pages, so only the pixel size would apply there. | Open | |
| Q2 | How is the image text shown and stored? Suggested: appended at the end of the page or slide text under a marker like `[Image text, page 12]` or `[Image text, slide 4]`; in DOCX, placed where the image appears under `[Image text]`. It would be stored in `file_pages.text`, so search covers it with no schema change, and `ocr` would keep meaning "the whole page came from OCR". | Open | |
| Q3 | When OCR for a file reaches the 5-minute budget, what is done first? Suggested: pages with no text layer ([T031](T031-pdf-ocr.md)) first, then embedded images in page order; images not reached are skipped and `read_file` says so. | Open | |
