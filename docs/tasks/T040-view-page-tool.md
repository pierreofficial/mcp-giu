---
id: T040
title: view_page tool
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D07, D12]
depends_on: [T037, T038, T039]
pr: "https://github.com/pierreofficial/mcp-giu/pull/153"
issue: 41
---

# T040: view_page tool

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [design-system: pages and slides](../engineering/design-system.md#pages-and-slides)  
**Depends on:** [T037](T037-pdf-page-rendering.md), [T038](T038-pptx-slide-rendering.md), [T039](T039-read-file-tool.md)

## What

Add `view_page(contentId or url, course?, season?, page, inner_path?)` (named like `read_file`, see Decisions) returning one PDF page or PPTX slide (or a PNG/JPG file) as an MCP image, or, for a Word page, every picture on that page as separate MCP images.

## Why

The AI calls it only for pages whose diagrams matter ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

## How

1. Resolve the file like `read_file`, find `image_path` for the page.
2. Return the image content. If the page has no image yet, queue an on-demand `render` job for that page ([T037](T037-pdf-page-rendering.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)), wait for it up to 20 seconds like `read_file`'s extraction wait, and return `still_processing` only if it isn't drawn by then. Return `not_found` for an out-of-range page.
3. For a Word (.docx) page, return every picture on the page as a separate image, read from the kept original (`docx_page_images`, [T033](T033-docx-extraction.md)), in document order (Q1). EMF and WMF pictures are skipped, and a text note says they were left out (for example how many). A page whose only pictures are EMF or WMF returns just the note.
4. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] A PDF page and a PPTX slide come back as images (M4 milestone check). `tests/integration/test_view_page_tool.py`: `test_a_pdf_page_is_drawn_while_view_page_waits_then_returned_as_an_image`, `test_a_pptx_slide_is_returned_as_an_image` (LibreOffice faked, as in [T038](T038-pptx-slide-rendering.md)'s tests); PNG and JPG files: `test_a_png_or_jpg_file_is_returned_as_it_is`.
- [x] A Word page with two pictures returns both, as two separate images (test). `test_a_word_page_returns_each_picture_in_document_order`.
- [x] A Word page with an EMF or WMF picture returns its other pictures and a note saying the EMF or WMF picture was left out (test). `test_emf_and_wmf_pictures_are_left_out_with_a_note`, `test_a_word_page_with_only_emf_pictures_returns_just_the_note`.
- [x] An out-of-range page returns `not_found`. `test_a_page_past_the_end_is_not_found_and_nothing_is_queued`, and for slides in `test_a_pptx_slide_is_returned_as_an_image`.
- [x] An unrendered page queues a render job for that page only and returns `still_processing` (test). `test_a_page_not_drawn_in_20_seconds_is_still_processing` (fake clock, no worker); `test_a_pdf_page_is_drawn_while_view_page_waits_then_returned_as_an_image` checks that only that page is queued, once.

## Decisions

- Named like [T039](T039-read-file-tool.md) `read_file`: `contentId` with its `course` (and optionally `season`), or the file link `url`, plus `inner_path` for a file in a ZIP. There is no per-user content cache yet ([T041](T041-per-user-cache.md)). The file is found on the student's own course page and downloaded and extracted as for `read_file` (same 20-second wait), so a student never sees a page of a file their course page doesn't list ([D06](../tdr/D06-shared-file-cache-access-rule.md)).
- An unrendered page waits for its render (user's answer during review): the `render` job is queued and `view_page` waits up to 20 seconds for the image, polling like `read_file`'s extraction wait (the same `FileReader` wait), then returns the image. Only if it isn't drawn by then does it return `still_processing` with the same call to retry. Asking again while the job is queued or running queues nothing more. A file not yet extracted can wait twice: up to 20 seconds for extraction, then up to 20 seconds for the page image.
- A Word page returns its pictures first, then the note: `_(1 EMF or WMF picture on this page left out: this format can't be shown as an image)_` (or "N EMF or WMF pictures"). A Word page with no pictures returns a note pointing to its text with `read_file`, not an error.
- A file type with no page images (Excel, code, txt, csv) returns `unsupported` with the `read_file` call; a ZIP without `inner_path` returns `unsupported` with its listing call; a page whose render failed returns `unsupported` with the worker's safe message. A video item returns its link only, as in `read_file`.
- `page` is a number from 1; for a PowerPoint file it is the slide number.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What does `view_page` return for a Word (.docx) page, which has no rendered page image? | Answered | Every picture on the page as a separate image; EMF and WMF pictures are skipped with a note saying they were left out. (owner, 2026-12-20) |
