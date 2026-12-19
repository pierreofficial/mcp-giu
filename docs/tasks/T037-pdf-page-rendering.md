---
id: T037
title: PDF page rendering
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07, D06, D12]
depends_on: [T030]
pr: ""
issue: 38
---

# T037: PDF page rendering

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T030](T030-pdf-text-extraction.md)

## What

Worker `render` handler: render PDF pages to PNG with PyMuPDF and store `image_path`.

## Why

Diagrams, charts and equations need the page image ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Render with PyMuPDF as PNG at about 150 DPI, with the long side about 1600 px (Q2).
2. Render on demand (Q1): when [`view_page`](T040-view-page-tool.md) asks for a page with no image, a `render` job renders that page only, from the original kept in the shared file cache ([D12](../tdr/D12-keep-originals-render-on-demand.md)). No CMS request is needed.
3. Write the image to the volume, set `file_pages.image_path`.

## Acceptance criteria

- [ ] A generated PDF page renders to a PNG on the volume (test).
- [ ] The PNG's long side is about 1600 px (test).
- [ ] `image_path` is set for rendered pages.
- [ ] Only the requested page is rendered, from the kept original, with no CMS request (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are page images rendered for all pages at extraction time, or on demand? Originals are deleted after extraction, so on-demand rendering needs a new download or keeping the original ([P04](../prd/P04-file-reading.md#open-questions), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)). | Answered | On demand, not eagerly. The original download is kept once in the shared file cache (not per user) instead of being deleted after extraction, so pages can be rendered later ([D12](../tdr/D12-keep-originals-render-on-demand.md)). (2026-12-19) |
| Q2 | Which image resolution and format for `view_page`? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | PNG at about 150 DPI, with the long side about 1600 px; PPTX slides are scaled to the same long side. (2026-12-19) |
