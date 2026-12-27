---
id: T160
title: Read already OCR'd text again with the new models
status: In Review
milestone: M7
related_prds: [P04, P10]
related_decisions: [D07, D12, D14]
depends_on: [T144, T150, T155]
pr: "https://github.com/pierreofficial/mcp-giu/pull/387"
issue: 386
---

# T160: Read already OCR'd text again with the new models

**Related:** [P04](../prd/P04-file-reading.md), [P10](../prd/P10-file-reading-quality.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Depends on:** [T144](T144-complete-file-reading.md), [T150](T150-pdf-tables.md), [T155](T155-ocr-models.md)

## What

The scanned pages and pictures of files that are already stored get their text from the PP-OCRv6 models, in the background.

## Why

[T155](T155-ocr-models.md) reads scanned pages and pictures with far fewer lost words, but only in new files. The lectures students use now would keep the old text: about 25 scanned pages and 511 pictures in production.

Owner request (2026-12-27): fix all the known problems, and make the server as fast and accurate as possible at passing course content to the AI.

## How

1. Every stored file is read again once after the next release, because T150 raised `EXTRACTION_VERSION` to 2 and that isn't deployed yet. The same pass now renews OCR text, so there is no version 3 and no second pass. **T160 has to ship in the same release as version 2.** If version 2 ships first, both numbers have to go to 3.
2. `OCR_VERSION` (2), next to `EXTRACTION_VERSION`, is the version OCR last changed in. Only files read before it have their OCR repeated, so a later version for something else doesn't repeat it.
3. PNG and JPG files join the types that are read again.
4. The renewal uses the normal `ocr` jobs, behind every other job. Pages that have no OCR text yet go first, because the batches of one file share 5 minutes.
5. The old text stays until the new one is saved. OCR that fails, finds nothing or runs out of time doesn't replace it.
6. A page with several pictures is replaced as a whole, but an error in one picture looks like "no text". So a picture that gives no text now keeps its old text. If the old text can't be matched to the pictures, because one of them had none, the page keeps all its old text when fewer pictures give text now.
7. The job marks pages that already have OCR text with `renew`, and `read_file` doesn't name those as still being read.
8. Text that comes out the same isn't written. When only OCR is renewed, the file's fingerprint, the images drawn and their marks stay as they are.
9. The worker looks for older files 2 minutes after it starts, at every start. During a deploy the old worker could otherwise still take the new jobs and read them with the old models.

## Acceptance criteria

- [x] Scanned pages and pictures of stored files get their text from the new models in the same pass as T150's. Evidence: `test_ocr_text_from_before_the_ocr_version_is_renewed` (PDF, PNG, ZIP) and the measurement below.
- [x] A later version that doesn't change OCR doesn't repeat it. Evidence: `test_ocr_is_not_repeated_after_a_version_that_did_not_change_it`.
- [x] A page keeps its old text until the new one is saved, and for good if OCR fails or finds nothing. Evidence: `test_ocr_text_stays_when_it_is_not_renewed`, `test_no_image_loses_its_text_when_a_page_is_read_again`.
- [x] A page with old text isn't named as still being read, and one without is. Evidence: `test_ocr_text_from_before_the_ocr_version_is_renewed`, `test_what_ocr_never_reached_is_read_first_and_named`.
- [x] New files come first. Evidence: eight files that arrived during the pass were ready after 3 to 17 s.
- [x] No CMS request, no migration and no personal data in logs. Evidence: the code reads only the kept original and adds no log line.
- [x] A worker restart loses nothing and doesn't loop. Evidence: a worker killed in the middle of a file (below).
- [x] Pages with the same text aren't written, and images already drawn stay. Evidence: `test_pages_with_the_same_ocr_text_are_not_written`; in the measurement none of the 48 unchanged pages was written and all 102 images stayed.

## Measurement

The production image with 1 CPU and 2 GiB. The store has 16 files (PDF, PowerPoint, Word, PNG) with 27 scanned pages and 310 pictures (on 175 pages or slides), read by the old models. 21 pages with known text are in it twice: as a scanned PDF and as pictures on slides. Two rounds; other work was running on the PC.

| | Round 1 | Round 2 |
|---|---|---|
| Whole pass | 350 s | 358 s |
| CPU time | 329 s | 335 s |
| Longest renewal of one file (21 scanned pages) | 87 s | 80 s |
| Files with 24 pictures, each | 15–18 s | 15–19 s |
| A new text PDF that arrives in the middle is ready after | 5.3 / 2.7 / 7.1 / 17.4 s | 3.9 / 2.9 / 5.2 / 4.7 s |
| Peak memory | 1,198 MiB | 1,179 MiB |

| Lost, of the known text | Before | After (both rounds) |
|---|---|---|
| Words on slides, scanned pages | 12.8% | 0.9% |
| Words on dense pages, scanned pages | 50.3% | 2.0% |
| Numbers, scanned pages | 73 of 288 | 12 |
| Words on slides, pictures | 13.6% | 0.9% |
| Words on dense pages, pictures | 39.2% | 4.4% |
| Numbers, pictures | 61 of 288 | 27 |

- No page's new text is clearly shorter: of 202 pages, none lost more than 10% of its characters and 30 gained more than 10%.
- No file reached the 5-minute limit. At about 4 s per full page, a file would need about 70 scanned pages. Production has about 25 in all.
- A worker killed (SIGKILL) in the middle of a file: the next worker finished it after the 3-minute lease. One job ran twice, and all the text was the same as in round 1. That run took 462 s and peaked at 1,272 MiB.
- Expected in production: 10 to 20 minutes for 25 scanned pages and 511 pictures. This scales the result to those numbers (about 9 minutes) and allows for a slower CPU there; it isn't measured.

## Blockers

None.

## Open questions

None.
