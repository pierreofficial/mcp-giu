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

Add `view_page(contentId, page, inner_path?)` returning one PDF page or PPTX slide (or a PNG/JPG file) as an MCP image.

## Why

The AI calls it only for pages whose diagrams matter ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Resolve the file like `read_file`, find `image_path` for the page.
2. Return the image content. If the page has no image yet, queue an on-demand `render` job for that page ([T037](T037-pdf-page-rendering.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)) and return `still_processing`. Return `not_found` for an out-of-range page.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] A PDF page and a PPTX slide come back as images (M4 milestone check).
- [ ] An out-of-range page returns `not_found`.
- [ ] An unrendered page queues a render job for that page only and returns `still_processing` (test).

## Blockers

None.

## Open questions

None.
