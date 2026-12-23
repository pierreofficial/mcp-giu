---
id: T144
title: Course files reach the AI complete
status: In Review
milestone: M10
related_prds: [P04, P10]
related_decisions: [D07, D14]
depends_on: [T084, T101]
pr: "https://github.com/pierreofficial/mcp-giu/pull/352"
issue: 346
---

# T144: Course files reach the AI complete

**Related:** [P04](../prd/P04-file-reading.md) (R1, R2, R13), [P10](../prd/P10-file-reading-quality.md) (R4), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decisions 3 and 4)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: pages and slides](../engineering/design-system.md#pages-and-slides), [operations: files read again](../engineering/operations.md#files-read-again-after-an-extraction-change), [results](../engineering/reading-benchmark.md#complete-course-files-t144-before-and-after)  
**Depends on:** [T084](T084-compact-page-text.md), [T101](T101-worker-priority-chunked-ocr.md)

## What

Everything a student could ask about in a course file reaches the AI as text, or the AI is told which page to open with `view_page`. Nothing is lost silently, and reading doesn't get noticeably slower.

## Why

Owner request: check what content could get lost when a student asks for it, without making reading slow. An audit of 109 real course files on `main` at `8e3f362` found:

- 16 of 31 ZIPs hold a Jupyter notebook, which was listed as "unsupported file type".
- PowerPoint puts a text box holding an equation in `mc:AlternateContent`, which was skipped with its ordinary text. Equations in normal boxes and chart data were lost too.
- PDF vector drawings, and charts, SmartArt, embedded objects and picture fills on slides, got no `view_page` note.
- A file whose OCR reached the 5-minute limit was refused as a whole, with the pages already read.
- Word text boxes, tracked insertions, form fields, nested tables and equations were dropped.

## How

1. **Notebooks** (`extract/notebook.py`): cells and their text outputs in order, pictures and embedded data named and never copied, an output over 6,000 characters cut in the middle with a visible note. Used alone and inside a ZIP, within the existing size and ZIP limits. `.text` is read as `.txt`.
2. **PowerPoint and Word:** one branch of wrapped content is read (`mc:Choice` if it has a shape, otherwise `mc:Fallback`). Equations become one line of text (`extract/equations.py`). Chart data becomes a table and SmartArt lines. Word text boxes, tracked insertions, form fields and nested tables are read.
3. **`view_page` notes:** `has_images` covers drawings. In PDFs a drawing needs arrowheads, a curve of many slanted segments, scattered marks, bars, or two small symbols with wires on opposite sides (circuits); boxes, table cells, backgrounds and shapes repeated on most pages don't count. Each page's pictures are looked at once, and crowded pages (over 300 small pictures) aren't decoded. A page that draws over 250,000 lines and shapes gets the note without being checked, to protect the worker's memory. A PDF page with a fraction, large operator, root or matrix gets `has_formula` (Q3). An error while computing the PDF notes keeps the page's text and is logged once per file.
4. **OCR limit:** pages are read one at a time. At the limit, the pages left are stored as not read (`PAGE_NOT_READ`), the file becomes `ready`, and `read_file` and `outline` name those pages.
5. **Stored files:** migration `0024` adds `files.extraction_version` and `file_pages.has_formula`. The idle worker reads older files again (`worker/reextract.py`) as [D14](../tdr/D14-compact-complete-file-reading.md) decision 4 describes.
6. **Measure** with [T083](T083-reading-benchmark.md), [T102](T102-concurrency-load-test.md), generated samples of each gap and public PDFs.

## Acceptance criteria

- [x] Notebooks are read alone and inside a ZIP: code, markdown and text outputs in cell order, no embedded image data in the text, long outputs cut with a visible note. `tests/unit/test_extract_notebook.py`.
- [x] PowerPoint text in wrapped boxes and equations are read once; chart text is read. `test_a_wrapped_box_gives_its_text_and_equation_once`, `test_the_fallback_is_read_when_the_choice_has_no_shape`, `test_an_equation_in_a_normal_box_and_a_wrapped_equation_are_read`, `test_chart_values_are_read_and_the_slide_is_flagged`.
- [x] Pages and slides with a drawing, chart, SmartArt, embedded object or picture fill are flagged; decoration isn't. `test_drawings_are_flagged_and_decoration_is_not`, `test_pages_with_a_vector_drawing_are_flagged`, `test_tables_boxes_and_bullets_are_not_drawings`, `test_a_shape_repeated_by_the_template_is_not_a_drawing`. Checked by eye on public PDFs, see Results.
- [x] An error in the PDF drawing and formula checks doesn't lose text. `test_an_error_in_the_hints_keeps_the_text`, `test_a_slanted_quad_beside_a_line_is_read`.
- [x] When OCR time runs out, the pages read are returned and the others are named. `test_ocr_keeps_the_pages_read_before_the_time_limit`, `test_pages_ocr_did_not_reach_are_named_and_never_counted_as_read`, `test_outlines_name_the_pages_ocr_did_not_reach`.
- [x] PDF equations are checked with generated LaTeX and Office PDFs, and pages with an unreadable order are flagged. See Results and `tests/unit/test_extract_pdf.py`.
- [x] Stored files are read again from the original with no CMS request and without repeating OCR for unchanged pages. They stay readable, new files go first, and duplicate hiding and search still work. `tests/integration/test_reextract.py`.
- [x] The migration works with old and new versions side by side, and the previous image runs after it. Both columns have constant defaults. The previous image's integration tests on the migrated database: 639 passed, 17 skipped, 2 failed as expected (one compares the exact list of columns; the other also fails on `main` with this local database's sign-in setup).
- [x] Extraction and cached reads aren't noticeably slower. See Results.

## Results

Numbers and tables: [reading-benchmark](../engineering/reading-benchmark.md#complete-course-files-t144-before-and-after). In short:

- **Speed:** cached reads, calls and OCR time are the same. Extracting a PDF takes about 4 ms more a page (7 ms in drawing-heavy manuals), once per file in the worker.
- **PDF equations**, from LaTeX and from Word alike: superscripts and subscripts keep their order but lose their position (`E = mc2`, `x1 + x2 = 10`). Fractions, sums, integrals, roots and matrices are split over several lines with the fraction bar lost, and older LaTeX fonts turn a sum into `X` and an integral into `Z`. Those pages get the formula note: 7 of 7 in the generated files, against 1 before.
- **PDF drawings:** on 18 public lecture and paper PDFs (1,218 pages), every flagged page checked was a real figure. In a manual of circuit drawings 247 of 315 pages are flagged (some of the rest have no drawing); before, none of these vector drawings were. Slides built from decorated boxes (tilted boxes, badges, page-curl shadows) can still be flagged by mistake: 138 of the 446 pages without a picture in the manual of a LaTeX box package.

## Left out

- **Notebook pictures** are named (`[Image output, not shown]`); `view_page` can't open a notebook.
- **Word charts and SmartArt**, headers, footers and comments. `view_page` shows only a Word file's embedded pictures, so a note wouldn't help.
- **Newer PowerPoint chart types** (waterfall, treemap and similar) are flagged, but their data isn't read.
- **PDF drawings the rule misses:** diagrams made only of boxes and straight lines (their labels are in the text), horizontal bar charts, a plot with one simple line or few points, a circuit symbol on its own, separate transistors, and chips drawn as boxes with pins.
- **A new picture on a stored slide that already had one** (inside a wrapped box, with the slide's text unchanged) gets only the `view_page` note, not OCR, when the file is read again.
- **Nested ZIPs** stay unopened, as before; the listing says so.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How do files already in production benefit? | Answered | D14 decision 4: an extraction version on `files`, read again from the kept original with no CMS request, fingerprint and search index updated in the same transaction, slow OCR not repeated for unchanged text, and never ahead of students' new files (coordinator). (2026-12-23) |
| Q2 | What happens to a file when OCR reaches its limit? | Answered | The pages already read are returned and the pages not read are named, so the AI never treats the file as complete (coordinator). This changes T101's "makes the file `failed`". (2026-12-23) |
| Q3 | Is maths OCR needed for PDF equations? | Answered | No. A `view_page` note on pages whose order is unreadable is enough (coordinator). (2026-12-23) |
| Q4 | Which decoration must not be flagged as a drawing in PDFs? | Answered | Coloured table cells, boxes behind text, title bars and corner triangles (coordinator, from real pages). (2026-12-23) |
