---
id: T149
title: Page images arrive fast, and only where the app can show them
status: In Review
milestone: M10
related_prds: [P04, P10]
related_decisions: [D05, D06, D07, D12, D14]
depends_on: [T147, T154]
pr: "https://github.com/pierreofficial/mcp-giu/pull/391"
issue: 373
---

# T149: Page images arrive fast, and only where the app can show them

**Related:** [P04](../prd/P04-file-reading.md) (R3, R4, R11), [P10](../prd/P10-file-reading-quality.md) (R13, R15), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Engineering:** [architecture](../engineering/architecture.md), [design-system: what each app gets](../engineering/design-system.md#what-each-app-gets), [operations: lecture images switch](../engineering/operations.md#lecture-images-switch), [reading benchmark](../engineering/reading-benchmark.md)  
**Depends on:** [T147](T147-images-per-part.md), [T154](T154-ocr-threads.md)

## What

A page opened with `view_page` is drawn at once, whatever else the worker is doing, and one call opens several pages. `read_file` gives each AI app the images it can see, or says which drawings it can't.

## Why

Owner request (2026-12-27): images don't always arrive, and the link between the content and the AI is what this product is for.

- **Slow:** from 2026-12-23 to 2026-12-27 a `view_page` call in production took 7.9 s (p50) and 20.7 s (p95); 9 of 79 ended in `still_processing`. A page waited for the OCR batch that was running (3 to 31 s), and each page then started its own process (about 0.6 s, for about 0.07 s of drawing).
- **Not seen:** in the owner's tests, ChatGPT sees the images of `view_page` but not those attached by `read_file`, and Gemini's app sees neither. The server sent them, and the AI didn't know what it was missing.
- **Late:** a new file's first images came after its OCR ([T147](T147-images-per-part.md) Q3).

## How

1. **A page lane in the worker** (`worker/page_lane.py`): a thread that takes only `render` jobs, all queued pages of one document together, and draws them in one child process that is already started. A deck is converted to PDF in a second thread.
2. **Background work pauses** (`worker/background.py`): the OCR and image children are stopped while a page is drawn and go on where they were. The container has one CPU as a quota, so a lower priority alone doesn't free it.
3. **OCR lets others go first** (`worker/ocr.py`): between two pages or images it runs a waiting student's extraction, then a new file's first 8 important images (`FirstImages` in `worker/visuals.py`). That time doesn't count in the 5-minute OCR limit.
4. **No waiting for the next poll** (`worker/listen.py`): a queued job sends a Postgres notification that wakes the worker, and the web process looks every 0.25 s. The poll every second stays as the fallback.
5. **`view_page` takes `pages`** (`"3, 7, 12-14"`) next to `page`, which is no longer required. A reply has at most 8 images and 4 MB, and names the other pages with a ready call. Up to 16 asked pages are drawn, so the second call finds its images.
6. **Each app gets what it can see** (`ai_apps.py`, by the OAuth client's name): images attached (Claude and every unknown app, as before), text with one `view_page` call (ChatGPT), or text that names the drawings the student must open (Gemini's app).
7. **Closing slides** (`ends_with_questions` in `tools/compact.py`): a slide with only "Questions?" and names takes no image place, like "Thank you". It is decided when the file is read, so stored files need no second look.
8. **A scan can be seen before it is read** (`scans` in `tools/files.py`): the images of its important pages are attached (or named, for ChatGPT) while OCR still runs. A read with no text to give waits up to 8 seconds for them.
9. **The first reply has the images** (`wait_for_images`, `unfinished`): a read waits up to 8 seconds for its part's images, also while the file is in OCR. For ChatGPT it waits only until the pages have been looked at, so that the reply names them in its `view_page` call; for Gemini's app it doesn't wait. A part where the extraction saw no picture or drawing doesn't wait, and neither does the first read of a PowerPoint file of 10 MB or more, which takes longer than 8 seconds to convert (`LARGE_DECK_BYTES`).
   - After a wait of the full 8 seconds in which nothing moved (the worker isn't running), the file's next reads don't wait for a minute (`NO_PROGRESS_SECONDS`).
10. **What a busy worker may not spoil:**
   - Only the time spent waiting for the image child counts in its limits, so work done between two steps doesn't throw a finished image away (`PageChild.call`, `choose_pages`).
   - A LibreOffice that timed out or was killed for lack of memory isn't the deck's fault for good. `view_page` says to ask again in about 10 minutes, and the third time is kept (`converted/<sha256>.retry`, `MAX_INTERRUPTIONS`). An error LibreOffice reports itself is kept at once, as before.
   - A database that is away for a moment doesn't mark a page as failed: its job runs again.
   - After `SIGTERM` the page lane claims no more pages, also while the main loop finishes its job.
11. **No drawing is hidden** (`folds_into` in `tools/compact.py`): pages with the same title and different diagrams were folded as build steps, and only the last one was shown or named. A page with something to see now keeps its own place; build steps of text still fold.

No migration: one job row per page stays, so the old and new versions of web and worker can run side by side.

## Acceptance criteria

- [x] A page is drawn while OCR, another file's extraction or background images go on. Evidence: `test_page_lane.py::test_a_background_child_stands_still_while_a_page_is_drawn`, and the table below.
- [x] `view_page` takes several pages, bounds its reply and names every page left out; one-page calls are unchanged. Evidence: `test_view_page_tool.py`, for example `test_pages_over_the_limit_are_named_with_the_call_that_shows_them`.
- [x] Pages of one document asked for together are drawn in one process. Evidence: `test_page_lane.py::test_the_lane_draws_a_document_s_pages_in_one_child`.
- [x] ChatGPT gets no attached images and one call for the part's important pages. Evidence: `test_read_file_images.py::test_an_app_that_drops_attached_images_gets_one_call_that_shows_them`.
- [x] Gemini's app gets no images and is told which pages hold drawings, and to tell the student. Evidence: `test_read_file_images.py::test_an_app_that_shows_no_images_is_told_which_pages_the_student_must_open`, and the same for `view_page`.
- [x] An unknown app gets what it got before. Evidence: `test_read_file_images.py::test_an_app_not_known_gets_what_claude_gets`.
- [x] A new file's first images come before its OCR, and a file opened meanwhile doesn't wait for the batch. Evidence: `test_page_lane.py::test_first_images_come_before_the_scanned_pages_are_read`, `::test_a_file_opened_during_ocr_is_extracted_before_the_next_page`, and `test_read_file_images.py::test_a_scan_s_images_come_before_its_text`.
- [x] The first read of a file that needs OCR has its part's important images, or, for ChatGPT, the call that shows them. Evidence: `test_read_file_images.py::test_the_first_read_of_a_file_still_in_ocr_waits_for_what_the_app_can_use`, and the table below.
- [x] A finished image, a conversion that was killed, a database that was away and a stopping worker lose no page. Evidence: `test_page_lane.py::test_an_answer_that_came_while_the_worker_did_other_work_is_used`, `::test_pages_are_drawn_again_when_the_database_was_away`, `::test_the_lane_claims_nothing_once_the_worker_is_told_to_stop`, and `test_render_job.py::test_an_interrupted_conversion_is_tried_again_later`.
- [x] A new file without pictures or drawings answers as soon as its text is ready. Evidence: `test_read_file_images.py::test_only_a_part_with_a_picture_or_drawing_waits_for_the_look_at_its_pages`, and the table below.
- [x] A "Questions?" slide with names takes no image place; one with a question on it keeps it. Evidence: `test_read_file_images.py::test_a_questions_slide_with_names_takes_no_image_place_and_a_quiz_keeps_it`.
- [x] A page with a different drawing is never folded into another page, whether or not OCR finds words in it; build steps of text fold as before. Evidence: `test_read_file_images.py::test_diagrams_under_one_title_are_each_attached_or_named`, `test_compact.py::test_pages_with_a_picture_never_fold_even_with_the_same_words`, `::test_build_steps_fold_into_the_fullest_page`.
- [x] The access rule, the images switch, complete text and the number of CMS requests stay the same. Evidence: the existing tests of `read_file`, `view_page` and the switch pass.

## Blockers

None.

## Results

Before is `main` at `6e45c70`, after is this branch at `c87210c`; the first reply of a new deck was measured again on the final version. The real worker ran in a container with 1 CPU and 2 GB. All numbers, the setup and the reply sizes are in the [reading benchmark](../engineering/reading-benchmark.md#page-images-t149-before-and-after).

| Median, seconds | Before | After |
|---|---|---|
| `view_page`, 1 page | 1.56 | **0.29** |
| `view_page`, 1 page while OCR runs | 7.91 | **0.56** |
| 8 one-page calls at once while OCR runs, until the last | 11.88 | **3.38** |
| New deck: first image / eighth image drawn | 11.77 / 12.97 | **5.25 / 6.52** |
| New deck: first reply | 1.10, without images | 7.30, **with its 8 images** (ChatGPT: 5.42, with the call for them) |
| New scan: first image | 162 | **6.70** |
| New text PDF with nothing to see: first read | 3.65 | **0.32** |
| Worker's peak memory, GiB | 1.58 | 1.42 |

- **The cost:** the first images now go before OCR, so the text inside a new file's pictures is complete 6 to 18 s later. The first reply of a new file with important pages also comes later (a deck: 7.30 instead of 1.10 s), because it brings its images.
- **The cost of never hiding a drawing:** in 14 public lecture PDFs with heavy animation (1,491 pages, 277 build groups), 455 of 1,087 folds stop once the pages have been looked at. In 255 of them the next page holds everything the earlier one had, at the same place, so those were real build steps; in 200 something was changed or removed. Reading those 14 files takes 57 `read_file` calls instead of 21, and about 57,600 tokens of text instead of 32,100. The 18 other sample files (no animation) don't change.
- **Not checked in the real apps:** how many images ChatGPT shows from one `view_page` call, whether Claude sees attached images, and the notice in Gemini's app. The closing-slide rule was tried on made-up slides only.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does Gemini's app show images from MCP servers in some form? | Answered (2026-12-27) | Not documented. Google's [help page](https://support.google.com/gemini/answer/17209137) and [developer pages](https://developers.google.com/connected-apps/mcp) say nothing on images in tool results; they document widgets shown to the student (MCP Apps). In the owner's test no image arrived. |
| Q2 | What about pages already queued by a client with the old tool list? | Answered (2026-12-27) | `page` alone works as before, and its jobs are drawn together. An app keeps the old list until its connector is refreshed, so `pages` may reach ChatGPT and Gemini only then. |