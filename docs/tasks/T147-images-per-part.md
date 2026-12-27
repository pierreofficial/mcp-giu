---
id: T147
title: Every important image reaches the AI while it reads
status: In Review
milestone: M10
related_prds: [P04, P10]
related_decisions: [D06, D07, D12, D14]
depends_on: [T145]
pr: "https://github.com/pierreofficial/mcp-giu/pull/361"
issue: 360
---

# T147: Every important image reaches the AI while it reads

**Related:** [P04](../prd/P04-file-reading.md) (R4, R6), [P10](../prd/P10-file-reading-quality.md) (R15), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 5)  
**Engineering:** [design-system: images with the text](../engineering/design-system.md#images-with-the-text), [operations: lecture images switch](../engineering/operations.md#lecture-images-switch), [reading benchmark](../engineering/reading-benchmark.md)  
**Depends on:** [T145](T145-lecture-images-with-text.md)

## What

A part of `read_file` ends at the text limit or once it holds 8 important images, whichever comes first. Following the next calls to "End of file" then gives every important image of the file.

## Why

Owner request. With at most 3 images a part, a full read of real course files attached 117 of 483 important pages. The rest were listed with `view_page` calls the assistant may never make.

## How

1. **Where a part ends** (`tools/files.py`): `MAX_ATTACHED_IMAGES` (8) now limits the part, not only the images in it. Important pages with an image, or queued for one, count. A part still ends between pages, and never inside a folded build group. It also ends before the image that would take the reply over 4 MB; an image larger than that alone is listed.
2. **Footer:** an unfinished part says how many important pages are still to come, or that the pages after it may have images when they are not checked yet.
3. **A short wait** (`store/reader.py`): when the worker is about to choose or draw the part's images, the call waits up to 8 seconds (`IMAGE_WAIT_SECONDS`). It doesn't wait while OCR, another file's extraction or another file's images come first. It queues nothing.
4. **Closing slides** (`is_closing_slide` in `tools/compact.py`): a "Thank you" slide is listed as "may hold a drawing" at most, so it takes no image place. This is decided when the file is read, so files already checked need no second look.
5. **Images switched off:** parts are as before this task: text only, no extra splitting, no wait, no count.

## Acceptance criteria

- [x] Reading to "End of file" attaches every important image that is ready, each once and next to its page's text, and gives every page's text once and in order (`tests/integration/test_read_file_images.py`).
- [x] A part ends at 8 images, at 4 MB of images or at the text limit, and `pages=` ranges continue the same way.
- [x] The footer of an unfinished part counts the important pages still to come.
- [x] An important page whose image isn't ready, failed or is too large is listed with its `view_page` call.
- [x] With images switched off, parts end where they did before.
- [x] A call waits at most 8 seconds for images, and only when the worker does them next.
- [x] A closing slide takes no image place and is still listed (`tests/unit/test_compact.py`).

## Blockers

None.

## Results

Same PC and files on both versions; details in the [reading benchmark](../engineering/reading-benchmark.md#every-important-image-while-reading-t147-before-and-after).

| | Before | After |
|---|---|---|
| Images delivered by reading to the end, 14 lecture decks | 48 of 653 | 653 of 653 |
| Images delivered by reading to the end, 14 papers and books | 78 of 100 | 100 of 100 |
| Calls per deck, p50 / p95 | 1 / 2 | 6 / 13 |
| Tokens to read a deck to the end, median, about | 11,500 | 73,400 |
| Cached call on a deck, ms, p50 / p95 | 197 / 889 | 183 / 907 |

A new deck usually needs OCR, so its first read gives the text at once and its images only when the part is read again (Q3).

Closing and cover slides in 46 public files (1,898 important pages): the closing rule caught 1 page and no real drawing. Page 1 is important in 23 of the 46 files, and nothing in its text separates a cover from a real drawing (Q2).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Wait for images on a first read? | Answered (2026-12-25) | Up to 8 s, and only if they are next. OCR comes first and takes longer than a read may wait. |
| Q2 | Stop cover slides from counting too? | Answered (2026-12-25) | No. No rule on their text separates a cover from a first page with a real drawing. |
| Q3 | Make a new file's first images before its OCR? | Answered (2026-12-27) | Yes, owner request. Done in [T149](T149-fast-page-images.md). |
| Q4 | Do Claude, ChatGPT and Gemini handle 8 images in one reply? | Answered (2026-12-27) | By the owner's tests: ChatGPT doesn't see images attached by `read_file`, only those of `view_page`; Gemini's app sees neither. Not checked for Claude. [T149](T149-fast-page-images.md) sends each app what it can see. |
