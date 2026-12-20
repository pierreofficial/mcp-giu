---
id: T037
title: PDF page rendering
status: Done
milestone: M4
related_prds: [P04]
related_decisions: [D07, D06, D12]
depends_on: [T030]
pr: "https://github.com/pierreofficial/mcp-giu/pull/132"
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

- [x] A generated PDF page renders to a PNG on the volume (test). Evidence: `tests/integration/test_render_job.py::test_requested_page_only_is_rendered_from_the_kept_original` and `::test_pdf_page_inside_a_zip_is_rendered_from_the_kept_zip`.
- [x] The PNG's long side is about 1600 px (test). Evidence: the same test checks it is 1598 to 1600 px; `tests/unit/test_render_pdf_page.py` checks A4 (1131 × 1600), Letter (1237 × 1600) and a 16:9 slide-sized page (1600 × 900), and that a small page stays at 150 DPI.
- [x] `image_path` is set for rendered pages. Evidence: the integration tests above check `file_pages.image_path` is set for the requested page only. A page that already has one is left alone (`::test_page_that_already_has_an_image_is_left_alone`).
- [x] Only the requested page is rendered, from the kept original, with no CMS request (test). Evidence: `::test_requested_page_only_is_rendered_from_the_kept_original` blocks Python network connections. It checks that the volume holds only the original and the one PNG, and that the PNG equals a render of the kept original.

## Decisions

- `render/pdf_page.py` `render_pdf_page` draws one page at 150 DPI and shrinks it so its long side is at most 1600 px. Small pages are not enlarged. It refuses pages over 4 million pixels, damaged or password-protected PDFs, and missing pages.
- The worker's `render` job (`worker/render.py`) renders inside `run_with_timeout` with a 60 s limit. It writes `pages/<file_id>/<page_no>.png`, or `pages/<file_id>/<sha256(inner_path)[:16]>-<page_no>.png` for a PDF inside a ZIP, then sets `image_path`. A failed render fails the job only, not the file.
- `store/render.py` `request_render(engine, file_id, inner_path, page_no)` is for [`view_page`](T040-view-page-tool.md). It returns `ready` with `image_path`, `queued`, `failed` with the job's error, `not_found` or `unsupported`.
  - It queues at most one `render` job per page, using a transaction advisory lock instead of a new unique index.
  - A failed render is not retried.
  - [T038](T038-pptx-slide-rendering.md) adds `pptx` to `RENDERABLE`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are page images rendered for all pages at extraction time, or on demand? Originals are deleted after extraction, so on-demand rendering needs a new download or keeping the original ([P04](../prd/P04-file-reading.md#open-questions), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)). | Answered | On demand, not eagerly. The original download is kept once in the shared file cache (not per user) instead of being deleted after extraction, so pages can be rendered later ([D12](../tdr/D12-keep-originals-render-on-demand.md)). (2026-12-19) |
| Q2 | Which image resolution and format for `view_page`? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | PNG at about 150 DPI, with the long side about 1600 px; PPTX slides are scaled to the same long side. (2026-12-19) |
