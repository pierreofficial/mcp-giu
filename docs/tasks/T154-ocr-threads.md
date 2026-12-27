---
id: T154
title: Run OCR on one thread
status: In Review
milestone: M7
related_prds: [P04]
related_decisions: [D07, D15]
depends_on: [T031, T074]
pr: "https://github.com/pierreofficial/mcp-giu/pull/371"
issue: 370
---

# T154: Run OCR on one thread

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Depends on:** [T031](T031-pdf-ocr.md), [T074](T074-embedded-image-ocr.md)

## What

Scanned pages and pictures are read sooner in production, with the same text.

## Why

`ocr_engine()` created `RapidOCR()` without a thread count, so ONNX Runtime started one thread per physical core it sees, for each of the three models (text detection, text direction, text recognition). It doesn't look at the container's CPU limit. The production worker may use 1 CPU ([D15](../tdr/D15-azure-container-apps-hosting.md)) but sees 2 physical cores, so two threads competed for one CPU.

Owner request (2026-12-27): fix all the known problems and make the server as fast and efficient as possible.

## How

1. `ocr_engine()` passes `intra_op_num_threads=1` and `inter_op_num_threads=1` to `RapidOCR`, which hands them to all three models.
2. RapidOCR accepts arguments it doesn't know without an error, so a test reads the thread counts back from the loaded models. A later version that renames the arguments then fails the test instead of silently going back to the default.
3. `EXTRACTION_VERSION` stays the same: the text doesn't change, so no file needs reading again.

If the worker gets 2 vCPU one day, measure again with 2 threads.

## Acceptance criteria

- [x] Each of the three OCR models runs with one intra-op and one inter-op thread. Evidence: `tests/unit/test_extract_ocr.py::test_each_model_runs_on_one_thread`, which fails without the change.
- [x] The existing OCR tests pass, including inside the Docker image. Evidence: the 71 tests of `test_extract_ocr`, `test_extract_embedded`, `test_worker_ocr` and `test_extract_text_and_image` pass on Windows and in the production image with 1 CPU and 2 GiB. CI's image job runs the full suite.
- [x] The text stays the same. Evidence: the measurement below.

## Measurement

Threads started by loading the three models, measured for this task on a PC with 8 physical cores and 16 logical ones:

| Where | Before | After |
|---|---|---|
| Windows | 21 | 0 |
| Production image | 45 | 0 |

The 45 stayed the same with a container limit of 1, 1.5 or 2 CPUs.

Time, measured by a separate performance session before this task: the production image with 1 CPU and 2 GiB, two rounds, alternating between 2 threads and 1.

| Files | 2 threads | 1 thread |
|---|---|---|
| 24 embedded images, mean | 1.92 / 2.06 s | 1.43 / 1.46 s |
| 1 dense full-page image | 24.7 / 22.5 s | 19.0 / 17.4 s |
| 6 scanned pages, mean | 2.47 / 2.74 s | 1.96 / 2.02 s |
| All 31, total | 85.5 / 88.4 s | 65.0 / 64.4 s |

- The text was identical on all 31, and on 21 lecture pages compared between 4 threads and 1.
- Peak memory didn't change: about 860-870 MiB.
- The 2 threads were set explicitly, to stand in for what production does. The default itself wasn't timed on a machine with 2 cores.

Production took 5.88 s per scanned page (25 pages) and 2.31 s per embedded image (511 images) before the change. The estimate after it is about 4.4 s and 1.7 s, to be checked after the release.

## Blockers

None.

## Open questions

None.
