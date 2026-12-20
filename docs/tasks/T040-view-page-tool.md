---
id: T040
title: view_page tool
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07, D12]
depends_on: [T037, T038, T039]
pr: ""
issue: 41
---

# T040: view_page tool

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [design-system: pages and slides](../engineering/design-system.md#pages-and-slides)  
**Depends on:** [T037](T037-pdf-page-rendering.md), [T038](T038-pptx-slide-rendering.md), [T039](T039-read-file-tool.md)

## What

Add `view_page(contentId, page, inner_path?)` returning one PDF page or PPTX slide (or a PNG/JPG file) as an MCP image, or, for a Word page, every picture on that page as separate MCP images.

## Why

The AI calls it only for pages whose diagrams matter ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Resolve the file like `read_file`, find `image_path` for the page.
2. Return the image content. If the page has no image yet, queue an on-demand `render` job for that page ([T037](T037-pdf-page-rendering.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)) and return `still_processing`. Return `not_found` for an out-of-range page.
3. For a Word (.docx) page, return every picture on the page as a separate image, read from the kept original (`docx_page_images`, [T033](T033-docx-extraction.md)), in document order (Q1). EMF and WMF pictures are skipped, and a text note says they were left out (for example how many). A page whose only pictures are EMF or WMF returns just the note.
4. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] A PDF page and a PPTX slide come back as images (M4 milestone check).
- [ ] A Word page with two pictures returns both, as two separate images (test).
- [ ] A Word page with an EMF or WMF picture returns its other pictures and a note saying the EMF or WMF picture was left out (test).
- [ ] An out-of-range page returns `not_found`.
- [ ] An unrendered page queues a render job for that page only and returns `still_processing` (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What does `view_page` return for a Word (.docx) page, which has no rendered page image? | Answered | Every picture on the page as a separate image; EMF and WMF pictures are skipped with a note saying they were left out. (owner, 2026-12-20) |
