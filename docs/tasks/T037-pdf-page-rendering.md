---
id: T037
title: PDF page rendering
status: Blocked
milestone: M4
related_prds: [P04]
related_decisions: [D07, D06]
depends_on: [T030]
pr: ""
---

# T037: PDF page rendering

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T030](T030-pdf-text-extraction.md)

## What

Worker `render` handler: render PDF pages to PNG with PyMuPDF and store `image_path`.

## Why

Diagrams, charts and equations need the page image ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Render with PyMuPDF at the resolution and format decided in Q2.
2. Render when Q1 decides (eagerly at extraction, or on demand).
3. Write PNGs to the volume, set `file_pages.image_path`.

## Acceptance criteria

- [ ] A generated PDF page renders to a PNG on the volume (test).
- [ ] `image_path` is set for rendered pages.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are page images rendered for all pages at extraction time, or on demand? Originals are deleted after extraction, so on-demand rendering needs a new download or keeping the original ([P04](../prd/P04-file-reading.md#open-questions), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)). | Open | |
| Q2 | Which image resolution and format for `view_page`? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Open | |
