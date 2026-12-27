---
id: T155
title: Read scanned pages and pictures with the PP-OCRv6 models
status: In Review
milestone: M7
related_prds: [P04]
related_decisions: [D07, D15]
depends_on: [T031, T074, T154]
pr: "https://github.com/pierreofficial/mcp-giu/pull/382"
issue: 377
---

# T155: Read scanned pages and pictures with the PP-OCRv6 models

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Depends on:** [T031](T031-pdf-ocr.md), [T074](T074-embedded-image-ocr.md), [T154](T154-ocr-threads.md)

## What

The text of scanned pages and pictures reaches the AI with far fewer lost words and numbers, and pictures are read in about a third of the time.

## Why

OCR used the PP-OCRv4 models bundled in the `rapidocr-onnxruntime` wheel. On 21 lecture and textbook pages turned into images, they lost 11% of the words on slides and 39% on dense pages, mostly by gluing words together, which also breaks `search`. They lost 61 of 288 numbers.

Owner request (2026-12-27): fix all the known problems, and make the server as fast and accurate as possible at passing course content to the AI.

## How

1. `extract/models/` holds the PP-OCRv6 models that find and read text, in two sizes: tiny (6.3 MB) and small (31.2 MB). The installed `rapidocr-onnxruntime` loads them by path.
2. Pictures use tiny. Scanned pages use small, because OCR is the only text the AI gets from them.
3. A scanned page on which small finds fewer than 3 lines is also read with tiny, and the longer text is kept. Small missed the line on 5 of 8 clean pages that had only one; tiny missed none.
4. RapidOCR's model for upside-down lines is off. It belongs to an older version and turned some upright lines over, which were then lost: tiny lost 5.5% of the words on slides with it and 1.3% without. Instead, a line read with a score under 0.8 is read again upside down, and the surer reading is kept. This also reads upside-down pages and the label of a chart's vertical axis.
5. The files are in the repository instead of being downloaded in the build. OCR then works the same in local development, CI and the image without an extra step, and a build doesn't depend on ModelScope. The cost is 37.5 MB in the repository and in the image.
6. The SHA-256 of all four files are checked in the image build and when `extract/ocr.py` is imported (about 55 ms). They are the ones in RapidOCR v3.10.0's own list. A missing or changed file stops the process, because the worker treats an error while reading a picture as "no text" and would hide it.
7. The files are licensed under Apache-2.0 at both sources (RapidAI's on ModelScope and PaddlePaddle's on Hugging Face). The licence and the attribution are in `extract/models/`.

**Not in this task:** files that OCR already read keep their old text. Reading them again is a separate task after [T150](T150-pdf-tables.md).

## Acceptance criteria

- [x] Embedded images use tiny, and scanned pages use small if a process with both sizes loaded peaks at 1,300 MiB or less. Evidence: `test_extract_ocr.py` checks which size each uses; the peak is 746 MiB in a mixed run and 1,080 MiB after 104 images and pages (below).
- [x] The models are inside the image, nothing is downloaded at runtime, and the build checks their SHA-256. Evidence: the `Dockerfile`; the tests in the image run without a network.
- [x] OCR works in local development and in CI's tests outside Docker without an extra step. Evidence: the files are in the package.
- [x] A missing or changed model fails loudly and never falls back to the bundled ones. Evidence: tests in `test_extract_ocr.py`; in the production image, importing the worker without a model stopped it with "can't be read", and the build's check stopped on a cut-off file with "has the wrong SHA-256".
- [x] Every loaded model runs with one intra-op and one inter-op thread. Evidence: a test reads them back from the loaded models of both sizes.
- [x] The licence of the exact files is checked and the attribution added. Evidence: `extract/models/LICENSE` and `extract/models/README.md`.
- [x] D07 and the module's docstring describe the new models.

## Measurement

The production image with 1 CPU and 2 GiB, `main` against this branch, alternating. Other work was running on the PC, so the times vary; the accuracy was the same in every round.

| | Before | After |
|---|---|---|
| 24 embedded images, s each (3 rounds) | 1.47 / 1.59 / 1.58 | 0.46 / 0.51 / 0.59 |
| One dense image, s (3 rounds) | 18.3 / 18.7 / 22.1 | 3.1 / 3.3 / 3.4 |
| 21 full pages, clean, s each (2 rounds) | 5.8 / 5.2 | 5.2 / 3.9 |
| 21 full pages, noisy, s each (2 rounds) | 4.4 / 4.5 | 4.2 / 4.0 |
| 6 pages with one line, s each (3 rounds) | 1.9 / 1.9 / 2.4 | 2.7 / 2.9 / 3.5 |
| Words lost on slides, clean / noisy | 11.1% / 12.8% | 1.0% / 0.9% |
| Words lost on dense pages, clean / noisy | 39.2% / 50.3% | 1.8% / 2.0% |
| Numbers lost, of 288, clean / noisy | 61 / 73 | 7 / 12 |
| Peak memory, mixed run of 31 images and pages, MiB (2 rounds) | 724 / 729 | 746 / 743 |
| Peak memory, all 104 images and pages, MiB (2 rounds) | 1,086 / 1,073 | 1,078 / 1,080 |
| Image size | 2,796 MB | about 37.5 MB more (the size of the files) |

- A full scanned page takes about as long as before. A nearly empty one takes about 45% longer, because it is read with both sizes; small alone would have lost the text of one of these six ("Fake typed cover").
- The 21 pages are born-digital pages turned into images, so that their true text is known. The six one-line pages are the test files' own scanned pages. No real full scan was measured.
- Words lost on six slides turned by 90, 180 and 270 degrees: 1.4%, 4.5% and 0% with small; 1.7%, 0.3% and 2.8% with tiny. With RapidOCR's own model for this, small lost 16.7%, 21.2% and 3.5%.
- Tiny for scanned pages too would lose 29 and 36 numbers instead of 7 and 12.

## Blockers

None.

## Open questions

None.
