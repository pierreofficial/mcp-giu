---
id: P04
title: File reading
status: Approved
last_updated: 2026-12-19
related_tdrs: [T06, T07, T09]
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
4. As a student, I ask "What's in the Lab 5 starter ZIP?" and get the file listing, then "Show me `Main.java`" and get that file's text.
5. As a student, I ask about a 200-page reference PDF and the assistant reads the first part, then asks for the next pages only if it needs them.
6. As a student, I ask "When is my evaluation slot?" and the Excel sheet comes through as a Markdown table.
7. As a student, I ask about a recorded lecture and get its Dacast link (no transcript).

## Requirements

| # | Requirement |
|---|---|
| R1 | `read_file(contentId \| url, pages?/slides?, inner_path?)` returns the file's text with page or slide markers (`Page n`, `Slide n`) and notes which pages contain images |
| R2 | Supported formats: PDF (text per page; OCR on pages with no text layer), PowerPoint (per slide: title, text boxes, tables, speaker notes), Word (headings, paragraphs and tables in order), Excel (each sheet as a Markdown table), ZIP (listing, or the text of `inner_path` read by its own type), code, txt and csv (as-is) |
| R3 | `view_page(contentId, page, inner_path?)` returns one PDF page or one PPTX slide as an **image**. PNG and JPG files are returned as images directly. Word files return their embedded images |
| R4 | Text first: the AI reads text by default (about 300–500 tokens a page) and asks for an image (about 1,500 tokens) only when a diagram, chart or equation matters ([T07](../tdr/T07-hybrid-file-reading-libreoffice.md)) |
| R5 | Videos return their Dacast links only |
| R6 | Large files are chunked: about 20 pages per call, with a "next" pointer telling the AI which range to ask for next ([design-system](../engineering/design-system.md#chunking)) |
| R7 | A student can only read a file whose link appeared in a course page fetched with **their own** CMS session ([T06](../tdr/T06-shared-file-cache-access-rule.md)). Otherwise the tool returns "not found" |
| R8 | A file is downloaded, extracted, OCR'd and rendered **once** and shared by everyone who has access. A changed file has a new URL (it carries the upload timestamp), so the cache never serves stale content |
| R9 | Downloads go through the student's CMS session in the web process. Extraction, OCR and rendering run in the worker, which has no credentials ([T09](../tdr/T09-web-owns-cms-worker-has-no-credentials.md)) |
| R10 | Slide images come from LibreOffice (PPTX → PDF once, then rendered). If that fails, the slide's embedded images are returned instead. Slide **text** never depends on LibreOffice |
| R11 | When a file is still being processed, the tool says so and how to retry, instead of blocking until a timeout. Short files should return in the same call |
| R12 | Encrypted, corrupt or unsupported files return a clear message with the file type, not a crash |

## Non-goals

- Video or audio transcription.
- Editing, converting or re-uploading files.
- Using Microsoft PowerPoint anywhere.
- Keeping original downloads after extraction (they are deleted; see open questions).

## Acceptance criteria

- [ ] PDF, scanned PDF, PPTX, DOCX, XLSX and ZIP fixtures return text inside the Docker image (M4).
- [ ] A PDF page and a PPTX slide return images inside the Docker image (M4).
- [ ] A 200-page generated PDF returns about 20 pages and a "next" pointer.
- [ ] `read_file` with `inner_path` returns the inner file's text; a missing `inner_path` returns the listing.
- [ ] Student B can't read a file that only appeared in student A's course page (isolation test, M5).
- [ ] A phrase inside a lecture PDF is found by `search` after reading or `sync` (M5, see [P05](P05-search-and-sync.md)).

## Open questions

| Question | Owner / when to decide |
|---|---|
| Are page and slide images rendered for all pages at extraction time, or on demand? The plan deletes original downloads after extraction, so on-demand rendering of a later page would need a new download by the web process. Options: render all pages eagerly; keep the original until rendering is done; re-download on demand | M4 |
| Size limit for a single download (very large ZIPs) | M4 |
| How long `read_file` waits for the worker before returning "still processing" | M4 |

## Related

- TDRs: [T06](../tdr/T06-shared-file-cache-access-rule.md), [T07](../tdr/T07-hybrid-file-reading-libreoffice.md), [T09](../tdr/T09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [architecture](../engineering/architecture.md#file-reading-flow), [data-model](../engineering/data-model.md#shared-file-cache), [design-system](../engineering/design-system.md#chunking)
- Milestones: M4 (`read_file`, `view_page`), M5 (shared cache with access rule)
