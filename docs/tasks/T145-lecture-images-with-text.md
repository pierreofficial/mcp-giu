---
id: T145
title: Important lecture drawings reach the AI with the text
status: In Review
milestone: M10
related_prds: [P04, P10]
related_decisions: [D06, D07, D12, D14]
depends_on: [T144]
pr: "https://github.com/pierreofficial/mcp-giu/pull/355"
issue: 354
---

# T145: Important lecture drawings reach the AI with the text

**Related:** [P04](../prd/P04-file-reading.md) (R3, R4, R8), [P10](../prd/P10-file-reading-quality.md) (R15), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: images with the text](../engineering/design-system.md#images-with-the-text), [operations: lecture images switch](../engineering/operations.md#lecture-images-switch)  
**Depends on:** [T144](T144-complete-file-reading.md)

## What

`read_file` attaches the images of the important pages of the part it returns, next to their text, so an explanation doesn't miss a drawing because the assistant didn't open it.

## Why

Owner request, for lectures of every faculty. In the 14 days before 2026-12-23 production answered 130 `read_file` calls and 2 `view_page` calls: a note that a page has a drawing isn't enough.

## How

1. **One rule** (`extract/pdf_visuals.py`) gives each PDF page a level: `important` (attached), `maybe` (listed) or `none`. It was tested on 458 pages of real courses before this task; T144's drawing signs (`extract/drawings.py`) are now part of it and give at most `maybe`. Slides are judged on the PDF LibreOffice makes of the deck, Word pages on their pictures. A slide with a chart, SmartArt or an embedded object, and a PNG or JPG file, is always important.
2. **Background work** (`worker/visuals.py`): when the worker has no job, it takes the newest stored file, chooses its pages, then draws the important ones, one short step at a time, in a child process at the lowest CPU priority (`worker/visual_child.py`). This covers new files and those stored before, without CMS requests. A failure leaves the text as it is and the page listed.
3. **`read_file`** attaches up to 3 images that are ready (`MAX_ATTACHED_IMAGES` in `tools/files.py`), each after its page's text with a label, and lists every other page with something to see, with its `view_page` call. It never waits for an image.
4. **Migration `0025`** adds `file_pages.visual`, `file_pages.visual_queued` and `files.visual_attempts`. They are null or have a default, so the previous image works with them.
5. **Switch:** `mcp-giu kill-switch --images on` pauses the images: text with notes, as in T144, and no background work.
6. The tool description, server instructions and `explain_file` prompt say that the images are part of the lecture.

## Acceptance criteria

- [x] The images of the important pages of a part come next to their text with the page number, at most 3 a reply, set by one constant (`tests/integration/test_read_file_images.py`).
- [x] `read_file` never waits for an image: a read before the worker looked at the file returns its text and names the pages.
- [x] Every page with something to see is attached or on exactly one line at the end, with a `view_page` call.
- [x] The text stays complete: 100% coverage in the [reading benchmark](../engineering/reading-benchmark.md), and parts end at the same pages whether images are ready or not. `view_page` works as before.
- [x] Stored files get it in the background, without CMS requests, after every waiting job, and stay readable meanwhile (`tests/integration/test_lecture_images.py`).
- [x] An error or a time limit in choosing or drawing never loses text or fails a file.
- [x] `main`'s code before this task passes its tests on the migrated database; the migration runs down and up again.
- [x] The switch turns images off and on without a new build.
- [x] Images are read only after the file's own access check ([D06](../tdr/D06-shared-file-cache-access-rule.md)).

## Blockers

None.

## Results

On 14 public PDFs ([full tables](../engineering/reading-benchmark.md#lecture-images-with-the-text-t145-before-and-after)): a cached call takes 415 ms instead of 351 (p50), a reply at most 14,408 tokens instead of 9,995, and a new small file is ready as fast while the worker draws (p50 0.68 s, before 0.67). The images take 2.2 MB and 5 s of background work per file on average. Real course files are measured outside the repo.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | A separate, smaller image for `read_file`? | Answered (2026-12-24) | No: one image per page, shared with `view_page`, so small labels stay readable and nothing is stored twice. On the measured pages, a JPEG of quality 85 when it is under 70% of the PNG saves 13% (mean 330 → 287 KB). |
| Q2 | Keep T144's drawing check? | Answered (2026-12-24) | As a sign inside the one rule. On 1,051 public pages it adds 3 real drawings the tested rule missed, as "may hold a drawing", and changes no attached page. |
| Q3 | Which 3 pages, when a part has more? | Answered (2026-12-24) | The first in page order. A score would need labelled data, and the others are listed. On 14 public PDFs, 3 images a reply attach 78 of 100 important pages in one full read, 5 attach 97 and 8 all of them; the number is to be compared on real files. |
| Q4 | Is drawing slides in advance too heavy? | Answered (2026-12-24) | No: 2 to 9 s of LibreOffice for a deck of 30 to 200 slides, once, at the lowest priority. A deck with no picture or drawing isn't converted. |
| Q5 | An environment variable for the switch, as for the CMS? | Answered (2026-12-24) | No: the database row reaches both `web` and `worker` at once, without a restart. |
| Q6 | Keep `read_file`'s structured output? | Answered (2026-12-24) | No: it repeated the text, and a client that prefers it would miss the images. |
| Q7 | Does every AI app show images inside a `read_file` reply? | Open | To be tried with a real file in Claude, ChatGPT and Gemini after the deploy; the switch is the fallback. |
