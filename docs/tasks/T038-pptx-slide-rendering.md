---
id: T038
title: PowerPoint slide rendering
status: Done
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T032, T037]
pr: "https://github.com/pierreofficial/mcp-giu/pull/134"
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

- [x] A generated PPTX slide renders to a PNG inside the image (test). Evidence: `tests/unit/test_render_pptx_slide.py::test_generated_slide_renders_to_a_png_with_libreoffice` converts a generated 3-slide deck (the middle slide hidden) with the image's LibreOffice and checks each page's text and picture. CI runs it in the image with `REQUIRE_LIBREOFFICE=1`, so it fails rather than skips if LibreOffice is missing. `::test_concurrent_conversions_use_separate_profiles` runs three conversions at once. `tests/integration/test_render_job.py::test_pptx_slides_are_rendered_from_the_deck_converted_once`, `::test_concurrent_slides_of_a_deck_convert_it_once` and `::test_pptx_slide_inside_a_zip_is_rendered` check the `render` job writes the PNG, sets `image_path` and converts each deck once.
- [x] The slide PNG's long side is about 1600 px (test). Evidence: the LibreOffice test checks 1600 × 1200 for a 4:3 deck and 1600 × 900 for a 16:9 deck. `::test_slide_long_side_is_about_1600_px` covers 4:3, 16:9 and portrait slides, and `::test_4_by_3_slide_is_enlarged_where_a_pdf_page_is_not` checks a 4:3 slide reaches 1600 px where a PDF page of that size stays at 1500 px.
- [x] A conversion failure falls back to embedded images (test). Evidence: `tests/integration/test_render_job.py::test_conversion_failure_falls_back_to_embedded_images` checks a slide with a picture is drawn from it, a slide without one fails its job with both reasons, and the failed deck is not converted again. `tests/unit/test_render_pptx_slide.py::test_fallback_draws_the_slide_pictures_where_they_sit`, `::test_fallback_places_pictures_inside_scaled_groups` and `::test_fallback_refuses_missing_slides_and_damaged_files` check the drawing.
- [x] A conversion running longer than 2 minutes is killed and reported (test). Evidence: `tests/unit/test_render_pptx_slide.py::test_conversion_past_the_time_limit_is_killed_with_its_children` runs a fake `soffice` that starts a child process, and checks that both are killed at the limit, that `ConversionTimeout` is raised and that the limit is 120 s. `tests/integration/test_render_job.py::test_an_interrupted_conversion_is_tried_again_later` checks the timeout is logged as a warning and the file stays `ready` ([T149](T149-fast-page-images.md) changed what follows a timeout).

## Decisions

- `render/pptx_slide.py` `convert_pptx_to_pdf` runs `soffice --headless --convert-to pdf` in a temporary folder.
  - Each run gets its own LibreOffice profile (`-env:UserInstallation`), so concurrent conversions don't clash.
  - Hidden slides are exported (`ExportHiddenSlides`), so PDF page *n* is slide *n*, as numbered at extraction ([T032](T032-pptx-extraction.md)). A PDF with a different page count is refused.
  - LibreOffice runs in its own process group. At the 2-minute limit the whole group is killed (on Windows, `taskkill /T`) and `ConversionTimeout` is raised.
- `render_slide` renders a converted page with `render_pdf_page` at a DPI high enough that the long side is always 1600 px. A 4:3 slide is 1600 × 1200 and 16:9 is 1600 × 900. PDF pages ([T037](T037-pdf-page-rendering.md)) are never enlarged, but slides are.
- The worker's `render` job (`worker/render.py`) converts each deck once.
  - The PDF is kept on the volume at `converted/<sha256(deck)>.pdf`. The name comes from the deck's bytes, so it is the same for every slide of a file or inner file, and a changed deck gets a new one.
  - Workers rendering slides of the same deck take a transaction advisory lock on the hash; the first converts and the others find the PDF.
  - A failed conversion is kept as `converted/<sha256(deck)>.error`, so later slides go straight to the fallback. Since [T149](T149-fast-page-images.md) one that timed out or was killed is first tried again, some minutes later and at most twice.
  - The slide PNG paths are the same as PDF pages: `pages/<file_id>/<slide_no>.png`, or `pages/<file_id>/<sha256(inner_path)[:16]>-<slide_no>.png` for a PPTX inside a ZIP.
- When conversion fails, the worker logs a warning and `render_slide_images` draws the slide's pictures where they sit on a blank, slide-sized page, rendered the same way. Pictures inside groups are placed through the group's scaling. Cropping and rotation are ignored, and pictures PyMuPDF can't read (for example EMF or linked images) are skipped.
  - [T032](T032-pptx-extraction.md) does not keep the pictures, so they are read from the kept deck when the slide is rendered.
  - A slide with no pictures fails its job with the conversion error and "The slide has no embedded images to show." Like other render failures, it fails the job only and is not retried.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the LibreOffice conversion timeout per file? ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md#open-points)) | Answered | 2 minutes. (2026-12-19) |
