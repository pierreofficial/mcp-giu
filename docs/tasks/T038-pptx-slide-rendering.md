---
id: T038
title: PowerPoint slide rendering
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T032, T037]
pr: ""
issue: 39
---

# T038: PowerPoint slide rendering

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T032](T032-pptx-extraction.md), [T037](T037-pdf-page-rendering.md)

## What

Worker `render` handler for PPTX: convert once to PDF with headless LibreOffice, render slides with PyMuPDF; if conversion fails, fall back to the slide's embedded images.

## Why

Slide images come from LibreOffice in the image; PowerPoint is never used ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Run `soffice --headless --convert-to pdf` in a temporary folder with a 2-minute timeout per file (Q1).
2. Render the resulting PDF's pages like [T037](T037-pdf-page-rendering.md) (on demand, PNG), scaled so the long side is about 1600 px, the same as PDF pages ([T037](T037-pdf-page-rendering.md) Q2).
3. On failure, store the slide's embedded images instead.
4. Test inside the Docker image with a generated PPTX.

## Acceptance criteria

- [ ] A generated PPTX slide renders to a PNG inside the image (test).
- [ ] The slide PNG's long side is about 1600 px (test).
- [ ] A conversion failure falls back to embedded images (test).
- [ ] A conversion running longer than 2 minutes is killed and reported (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the LibreOffice conversion timeout per file? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | 2 minutes. (2026-12-19) |
