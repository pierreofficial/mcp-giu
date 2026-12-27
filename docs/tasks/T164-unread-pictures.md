---
id: T164
title: Read the text in transparent and small pictures
status: In Review
milestone: M7
related_prds: [P04, P10]
related_decisions: [D07, D14]
depends_on: [T074, T145, T160]
pr: "https://github.com/pierreofficial/mcp-giu/pull/398"
issue: 395
---

# T164: Read the text in transparent and small pictures

**Related:** [P04](../prd/P04-file-reading.md), [P10](../prd/P10-file-reading-quality.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Depends on:** [T074](T074-embedded-image-ocr.md), [T145](T145-lecture-images.md), [T160](T160-renew-ocr-text.md)

## What

The words in two kinds of picture reach `read_file` and `search`, in PDF, PowerPoint and Word files:

- pictures with some kinds of transparency, which were never read
- small pictures that look like content: a small diagram, a few lines of code, a small table

## Why

A test on a real course of 26 files found 23 transparent pictures and about 20 useful small ones that `view_page` shows and `read_file` and `search` never mention.

- **Transparent:** decoding failed, the error was swallowed, and the page simply had no text for the picture.
- **Small:** only pictures of at least 25% of the page, or 300 px on both sides, were read.

Owner decision (2026-12-27): fix both. Small pictures are read on condition that logos aren't read along with them.

## How

1. **Transparent pictures.** A mask with a `Matte` colour gives the picture its own transparency. PyMuPDF refuses to add the mask on top of that. The picture's own transparency is now dropped first, and the mask is the one that counts.
2. **Small pictures.** One rule for all formats, in `extract/embedded.py`. Everything that was read before still is. A smaller picture is read too when all of this is true:
   - It covers at least 1.25% of its page, or 5% on the first and last page of the file, where a logo is shown larger.
   - It is on at most 2 pages of the file.
   - Its page has at most 20 pictures. More are icons, or pieces of one picture.
3. The rule needs only sizes and page numbers, so a logo is left out without being decoded.
4. The rule needs the whole file. Extraction and OCR both call `pictures_to_read` with the same pages, so the picture numbers match.
5. Which pages are important, and so which images come with the text, still depends on large pictures only.
6. A picture that can't be decoded leaves a `pictures_not_read` line in the log, with a count and the kind of error only.
7. The OCR process empties MuPDF's cache (up to 256 MB of decoded pictures and fonts) after each picture and each batch of pages, as the process that draws page images already does. Before, it grew over the pages of a heavy PDF.
8. No new version number. Version 2 of extraction and OCR ([T150](T150-pdf-tables.md), [T160](T160-renew-ocr-text.md)) isn't deployed yet, so every stored file is read again once anyway. **T164 has to ship in the same release as version 2.** If version 2 ships first, both numbers have to go to 3.

## Acceptance criteria

- [x] The text of transparent pictures is in `read_file` and `search`. Evidence: `test_a_pdf_picture_with_its_own_alpha_and_a_mask_is_read`, and the measurement below.
- [x] The text of small useful pictures is too, in PDF, PowerPoint and Word files. Evidence: `test_the_text_of_a_small_picture_is_read` (all three formats).
- [x] Logos, icons and bullets don't add text or noticeable work. Evidence: `test_a_small_picture_is_read_when_it_looks_like_content`, `test_icons_are_not_ocrd`, and the measurement. A few still get through (below).
- [x] No page loses text it had, and picture numbers still match between extraction and OCR. Evidence: `test_extraction_and_ocr_choose_the_same_pictures_in_a_crowded_pdf`; no lost word on 1,852 pages.
- [x] A picture that can't be read leaves a log line, without file names or content. Evidence: `test_a_picture_that_cannot_be_read_is_logged_without_its_content`, `test_a_picture_in_an_unknown_format_is_logged_at_extraction`.
- [x] The AI doesn't receive more page images, and first replies aren't slower. Evidence: no page's level changed, both versions make the same page images, and the first-reply times below.
- [x] Stored files get the new text in the background after the next release. Evidence: `test_transparent_and_small_pictures_of_a_stored_file_are_read`.

## Measurement

Everything ran in containers like production: a worker with 1 CPU and 2 GiB, a web container with 0.5 CPU and 1 GiB, and Postgres. `main` is at `2cbcb3f`. The course ran twice per version, in alternating order.

**Pictures of the course** (26 files, 431 pages)

| | `main` | T164 |
|---|---|---|
| Pictures chosen to be read | 172 | 234 |
| Read for the first time | – | 85 (62 small, 23 transparent) |
| Of these: useful text | – | 52, 12 of them in the same lab stored twice |
| Of these: noise | – | 20: 15 are one or two stray characters, 5 are logos or a single word |
| Of these: no text | – | 13 |
| Pages with new text | – | 68, with 820 new words |
| Pages that lost a word | – | 0 |
| Pages with another level, or other image, formula or OCR marks | – | 0 |
| Checked questions the text can't answer, of 47 | 5 | 1, a multiplicity on an arrow |

The page that no search could find before is now the first result.

**Public samples** (18 files, 1,421 pages): 211 pictures before, 216 after. Three pages have new text, one of them two stray characters. No page lost a word.

**Time and memory**

| | `main` | T164 |
|---|---|---|
| Course, first reply, sum (two runs) | 104.3 and 103.9 s | 80.1 and 88.6 s |
| Course, first reply, median | 1.49 and 1.46 s | 1.42 and 1.46 s |
| Course, OCR finished, sum | 342 and 369 s | 330 and 400 s |
| Course, OCR finished, slowest file | 23.8 and 25.4 s | 26.6 and 30.2 s |
| Course, worker peak memory | 892 and 894 MiB | 890 and 890 MiB |
| Public samples, first reply, sum | 101 s | 93 s |
| Public samples, OCR finished, sum | 331 s | 342 s |
| Public samples, worker peak memory | 1,367 to 1,591 MiB (three runs) | 1,320 to 1,496 MiB (four runs) |
| Course, images with the first reply | 0 | 0 |

- The runs differ by up to 20% from each other, because of other work on the same PC, so small differences in the table mean nothing. The added OCR work, measured alone, is 24 s for the whole course and 3 s for the public samples.
- One public PDF of 160 pages was slower in every run: its text was complete after 69 to 81 s, against 60 to 68 s. Measured alone it is about 3.5 s more on 38 s. Half of that is one transparent picture that failed at once before and is read now, and 0.3 s is listing the pictures of all pages. The rest is small differences on the other pictures.
- The sum of the first replies is lower because three files had no picture to read before and now have one. Their first reply comes at once and says that more text is on its way, instead of waiting for the page images.
- The first reply of two public files had between 0 and 5 page images, on both versions. It waits up to 8 seconds for them. Some arrived when making them took at most 9.3 s, and none when it took 9.7 s or more. Both versions make the same images.
- Reading 20 more pictures without the rule for the first and last page gave only logos.

### On top of T149, T151 and T163

The tables above compare with `main`. T164 now ships on top of three other changes, so the most important numbers were measured again there, before (`85a5290`) and after T164 and T165 together. These times were measured before the OCR process emptied its cache (step 7).

| | Before | After |
|---|---|---|
| Course, first reply, sum (two runs) | 143.4 and 142.2 s | 140.3 and 142.3 s |
| Course, first reply, median | 6.02 and 5.99 s | 5.95 and 5.88 s |
| Course, OCR finished, sum | 349 and 348 s | 397 and 402 s |
| Course, OCR finished, slowest file | 30.5 and 30.5 s | 32.5 and 32.0 s |
| Course, images with the first reply | 83 | 83 |
| Whole course loading at once, OCR finished | 380 s | 415 s |
| Public samples, first reply, sum (one run) | 131.7 s | 133.8 s |
| Public samples, OCR finished, sum | 364 s | 385 s |
| Pages that lost a word (course and public samples) | – | 0 |

First replies take longer than in the tables above because of T149: a reply waits up to 8 seconds so that the page images can come with it.

**Worker memory** (limit 2 GiB), measured per process with production's own entry point. The worker was never killed. Peak of the whole container:

| | Before | After, cache kept | After, cache emptied (this PR) |
|---|---|---|---|
| Heaviest public PDF alone, 160 pages | 1,300 to 1,352 MiB (three runs) | 1,351 to 1,436 MiB (four runs) | 1,176 to 1,201 MiB (three runs) |
| Eight heavy files, timed so that OCR, drawing and LibreOffice overlap | 1,398 MiB | 1,445 to 1,539 MiB (three runs) | 1,338 and 1,363 MiB |
| That PDF while the whole course loads | – | 1,419 MiB | not measured |
| Five heavy files, 5 seconds apart | – | 1,500 MiB | not measured |

- The peak was the OCR process, which kept MuPDF's cache and grew over the pages of a heavy PDF, with and without T164. In the 160-page PDF it now reaches 718 to 765 MiB instead of 853 to 1,001 MiB.
- Emptying the cache costs no measurable time: the 160-page PDF took 77 to 80 s, against 77 s in a run without it on the same evening, and the eight files 255 and 266 s, against 258 s. The text of all 1,101 pages is the same.
- In the run with 1,338 MiB one view failed in the test client, so 8 fewer pages were drawn. The run with 1,363 MiB drew the same pages as the one with 1,445 MiB.
- The memory numbers in the tables above are too high on both sides: they come from a test script that every child process loaded too, which production doesn't do.

**Still missed:** content smaller than 1.25% of its page, pages with more than 20 pictures, and arrows and multiplicities that OCR can't read. `view_page` shows them.

## Blockers

None.

## Open questions

None.
