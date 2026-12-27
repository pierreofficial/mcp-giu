---
id: P04
title: File reading
status: Approved
last_updated: 2026-12-27
related_tdrs: [D06, D07, D09, D14]
---

# P04: File reading

## Problem

Most GIU course content is files: lecture slides as PDF or PowerPoint, lab manuals, assignment specs, Excel sheets with evaluation slots, and ZIP archives with starter code. Some PDFs are scans with no text layer. To ask an assistant about them today, a student downloads each file and uploads it into the chat, which is slow on a phone and fills the context with whole files.

## Users

All students. Especially students revising a lecture, doing a lab, or reading an assignment spec on their phone.

## User stories

1. As a student, I ask "Summarise the Week 2026-11-30 lecture in CSEN 401" and the assistant reads the slides as text, slide by slide, without me downloading anything.
2. As a student, I ask "Explain the diagram on slide 14" and the assistant looks at that one slide as an image.
3. As a student, I ask about a scanned PDF of old exam questions and the assistant still reads it, because scanned pages are OCR'd.
4. As a student, I ask about a code screenshot pasted into a lecture PDF or slide, and the assistant reads the code, because large embedded images are OCR'd too (R15).
5. As a student, I ask "What's in the Lab 5 starter ZIP?" and get the file listing, then "Show me `Main.java`" and get that file's text.
6. As a student, I ask about a 200-page reference PDF and the assistant reads it chunk by chunk until the end of the file, because each answer says how much is left.
7. As a student, I ask "When is my evaluation slot?" and the Excel sheet comes through as a Markdown table.
8. As a student, I ask about a recorded lecture and get the link to its video file on the CMS (no transcript).

## Requirements

| # | Requirement |
|---|---|
| R1 | `read_file(contentId \| url, course?, season?, pages?/slides?, inner_path?)` returns the file's text with page or slide markers (`Page n`, `Slide n`) with the images of the important pages next to their text and the other pages that hold, or may hold, a drawing listed at the end ([P10](P10-file-reading-quality.md) R15, [T145](../tasks/T145-lecture-images-with-text.md)) |
| R2 | Supported formats: PDF (text per page, with the tables drawn with lines as Markdown tables, [T150](../tasks/T150-pdf-tables.md); OCR on pages with no text layer), PowerPoint (per slide: title, text boxes, tables, equations, chart data, SmartArt text, speaker notes), Word (headings, paragraphs, text boxes, equations and tables in order), Excel (each sheet as a Markdown table), ZIP (listing, or the text of `inner_path` read by its own type), code, txt and csv (as-is), Jupyter notebooks (code, markdown and text outputs in cell order; [T144](../tasks/T144-complete-file-reading.md)) |
| R3 | `view_page(contentId \| url, course?, season?, page \| pages, inner_path?)` (the file named as in `read_file`) returns PDF pages or PPTX slides as **images**: one with `page`, several with `pages` (for example `"3, 7, 12-14"`), at most 8 images and 4 MB a reply. Pages left out are named with the call that gets them ([T149](../tasks/T149-fast-page-images.md)). PNG and JPG files are returned as images directly. A Word page returns every picture on it as a separate image; EMF and WMF pictures are left out with a note saying so ([T040](../tasks/T040-view-page-tool.md)). Page and slide images are at about 150 DPI with the long side about 1600 px, as PNG, or as JPEG when that is much smaller; slides are scaled to the same long side |
| R4 | Text first: the AI always gets the whole text (about 300–500 tokens a page). The images of the important pages (about 1,500 tokens each) come with the part they are in, at most 8 a part ([T147](../tasks/T147-images-per-part.md)), in the apps that show them; ChatGPT opens them with one `view_page` call, and Gemini's app is told which pages it can't see ([T149](../tasks/T149-fast-page-images.md)); it asks for any other image only when a diagram, chart or equation matters ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)) |
| R5 | Videos are files under `/Uploads/` on the CMS (MP4, MKV or WMV). They are returned as links only and never downloaded |
| R6 | Large files are chunked: about 10,000 tokens of compact text per call (characters ÷ 4), or 8 important images, whichever comes first, ending at a page boundary, with a footer saying how much of the file was read, how many important images are still to come, whether it is finished, and the exact call for the next pages ([design-system](../engineering/design-system.md#chunking), [T085](../tasks/T085-token-budgeted-chunks.md)). The first chunk starts with the file's size. Compact lossless text for every file type is in [T084](../tasks/T084-compact-page-text.md) ([P10](P10-file-reading-quality.md), [D14](../tdr/D14-compact-complete-file-reading.md)) |
| R7 | A student can only read a file whose link appeared in a course page fetched with **their own** CMS session ([D06](../tdr/D06-shared-file-cache-access-rule.md)). Otherwise the tool returns "not found" |
| R8 | A file is downloaded, extracted and OCR'd **once**, and each page is rendered at most once, and shared by everyone who has access. A changed file has a new URL (it carries the upload timestamp), so the cache never serves stale content. The original download is also kept once in the shared cache (not per user), and page and slide images are rendered in the background for important pages, and for the others when `view_page` first asks for the page ([D12](../tdr/D12-keep-originals-render-on-demand.md)) |
| R9 | Downloads go through the student's CMS session in the web process. Extraction, OCR and rendering run in the worker, which has no credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)) |
| R10 | Slide images come from LibreOffice (PPTX → PDF once, then rendered). If that fails, the slide's embedded images are returned instead. Slide **text** never depends on LibreOffice |
| R11 | When a file is still being processed, the tool says so and how to retry, instead of blocking until a timeout. Short files should return in the same call: `read_file` waits up to 20 seconds before saying the file is still being processed, and `view_page` waits as long again for a page image. A page a student waits for is drawn before OCR and background work ([T149](../tasks/T149-fast-page-images.md)) |
| R12 | Encrypted, corrupt or unsupported files return a clear message with the file type, not a crash |
| R13 | Limits: a download over 100 MB is refused and a download is stopped after 2 minutes; OCR is stopped after 5 minutes per file; a LibreOffice conversion is stopped after 2 minutes per file. Each limit returns a clear message. When OCR is stopped, the pages already read are returned and the pages not read are named ([T144](../tasks/T144-complete-file-reading.md)) |
| R14 | OCR reads English text only for now |
| R15 | Large embedded images are OCR'd too: in PDF pages that do have a text layer, in PowerPoint slides and in Word files (for example a screenshot of code or a table pasted as an image). Their text appears in `read_file` output and is searchable. The same 5-minute OCR budget per file and English-only OCR apply (R13, R14). "Large" means covering at least about 25% of the page or slide area, or at least 300×300 px (pixel size only in Word files). A smaller image is read too when it looks like content, such as a small diagram, a few lines of code or a small table, and not a logo or an icon ([T164](../tasks/T164-unread-pictures.md)). The text is added at the end of its page or slide under `[Image text, page n]` / `[Image text, slide n]`, or where the image appears in a Word file under `[Image text]`. When the budget runs out, pages with no text layer are OCR'd first, then images in page order; images not reached are skipped and `read_file` says so ([T074](../tasks/T074-embedded-image-ocr.md)) |
| R16 | Standalone PNG and JPG files (also inside a ZIP) are OCR'd too, so their text appears in `read_file` output under `[Image text]` and is searchable. The same limits as R15 apply: an image over 50 megapixels is not read (no text, no note), and the 5-minute OCR budget per file and English-only OCR apply; if the budget runs out first, the page says the image was not read ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)) |
| R17 | Text in a PDF that a person looking at the page can't see, such as white words on white paper, stays in the text and is marked where it stands, as `[Hidden text: …]`. The page's text asks the AI to tell the student that it is there and what it says. When it isn't certain that the text can't be seen, it isn't marked ([T165](../tasks/T165-hidden-text.md)) |

## Non-goals

- Video or audio transcription.
- Editing, converting or re-uploading files.
- Using Microsoft PowerPoint anywhere.
- Arabic OCR, for now (R14). It may be added later.

## Acceptance criteria

- [ ] PDF, scanned PDF, PPTX, DOCX, XLSX and ZIP fixtures return text inside the Docker image (M4).
- [ ] A PDF page and a PPTX slide return images inside the Docker image (M4).
- [ ] A large image of text inside a PDF page that has a text layer, a PPTX slide and a DOCX file returns its text (M4, R15).
- [ ] A standalone PNG or JPG of text returns its text (M4, R16).
- [x] A 200-page generated PDF returns about 10,000 tokens per call, says it is not the end of the file, and gives the next call; following the next calls reads every page ([T039](../tasks/T039-read-file-tool.md), [T085](../tasks/T085-token-budgeted-chunks.md)).
- [x] `read_file` with `inner_path` returns the inner file's text; a missing `inner_path` returns the listing ([T039](../tasks/T039-read-file-tool.md)).
- [ ] Student B can't read a file that only appeared in student A's course page (isolation test, M5).
- [ ] A phrase inside a lecture PDF is found by `search` after reading or `sync` (M5, see [P05](P05-search-and-sync.md)).

## Open questions

None.

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| Are page and slide images rendered eagerly or on demand? | On demand, except important pages, which the idle worker draws in advance since 2026-12-24. The original download is kept once in the shared file cache instead of being deleted, so pages can be rendered later ([D12](../tdr/D12-keep-originals-render-on-demand.md)) |
| Size limit and timeout for a single download | 100 MB; 2 minutes (R13) |
| How long `read_file` waits before returning "still processing" | 20 seconds (R11) |
| OCR of large embedded images on pages that have text, and in PPTX and DOCX | Yes (R15) |
| Which embedded images are read, how their text is shown, and the OCR order when the budget runs out | At least about 25% of the page or slide area, or at least 300×300 px (pixel size only in Word), and smaller ones that look like content ([T164](../tasks/T164-unread-pictures.md)); `[Image text, page n]` / `[Image text, slide n]` at the end of the page or slide, `[Image text]` in place in Word; pages with no text layer first, then images in page order, skipped images noted (R15, [T074](../tasks/T074-embedded-image-ocr.md)) |
| Image resolution and format for `view_page` | PNG (or a much smaller JPEG, since 2026-12-24) at about 150 DPI, long side about 1600 px; PPTX slides scaled to the same long side (R3, [T037](../tasks/T037-pdf-page-rendering.md) Q2) |
| OCR languages and timeout | English only for now; 5 minutes per file (R13, R14) |
| LibreOffice conversion timeout | 2 minutes per file (R13) |

### Decided (2026-12-20)

| Question | Decision |
|---|---|
| Are videos Dacast links? | No. CMS videos are MP4, MKV or WMV files under `/Uploads/`; they are returned as links only and never downloaded (R5) |
| What does `view_page` return for a Word page? | Every picture on the page as a separate image; EMF and WMF pictures are left out with a note saying so (R3, [T040](../tasks/T040-view-page-tool.md)) |
| Are standalone PNG and JPG files OCR'd? | Yes, with the same limits as embedded images: not read over 50 megapixels, 5-minute budget per file, English only (R16) |

## Related

- TDRs: [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D14](../tdr/D14-compact-complete-file-reading.md)
- Engineering: [architecture](../engineering/architecture.md#file-reading-flow), [data-model](../engineering/data-model.md#shared-file-cache), [design-system](../engineering/design-system.md#chunking)
- PRD: [P09](P09-student-archive.md): archive files go through the same extraction and OCR pipeline. After a `search_archive` hit, `read_file` and `view_page` accept an `archiveId` ([T082](../tasks/T082-archive-file-reading.md))
- PRD: [P10](P10-file-reading-quality.md): file reading quality (reading benchmark and load test, compact lossless text, token-budgeted chunks, worker priority and partial OCR reads, `outline`, MCP prompts)
- Milestones: M4 (`read_file`, `view_page`), M5 (shared cache with access rule), M9 (student archive), M10 (file reading quality)
