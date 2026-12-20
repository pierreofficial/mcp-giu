---
id: T079
title: Archive processing through the shared pipeline
status: In Review
milestone: M9
related_prds: [P09, P04, P05]
related_decisions: [D13, D07, D09]
depends_on: [T077, T030, T031, T032, T033, T034, T035, T036, T074, T043]
pr: "https://github.com/pierreofficial/mcp-giu/pull/163"
issue: 80
---

# T079: Archive processing through the shared pipeline

**Related:** [P09](../prd/P09-student-archive.md) (R2), [P04](../prd/P04-file-reading.md), [P05](../prd/P05-search-and-sync.md), [D13](../tdr/D13-student-archive-import.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [architecture: student archive flow](../engineering/architecture.md#student-archive-flow), [data-model: student archive](../engineering/data-model.md#student-archive)  
**Depends on:** [T077](T077-archive-import.md), [T030](T030-pdf-text-extraction.md), [T031](T031-pdf-ocr.md), [T032](T032-pptx-extraction.md), [T033](T033-docx-extraction.md), [T034](T034-xlsx-extraction.md), [T035](T035-plain-text-and-image-files.md), [T036](T036-zip-inner-files.md), [T074](T074-embedded-image-ocr.md), [T043](T043-full-text-index.md)

## What

The worker processes imported archive files with the same extraction, OCR (including embedded-image OCR) and full-text indexing as CMS files, once, so each archive file's text is stored per page and is searchable.

## Why

Archive files are processed once through the same pipeline used for CMS files, and the result is shared ([P09](../prd/P09-student-archive.md) R2, [D13](../tdr/D13-student-archive-import.md) point 2). Processing stays in the worker, with no credentials and no CMS client ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).

## How

1. The worker claims archive `extract` jobs queued by [T077](T077-archive-import.md) like any other job ([T027](T027-job-table-and-worker.md)).
2. Run the existing extractors by file type ([T030](T030-pdf-text-extraction.md)–[T036](T036-zip-inner-files.md)) and OCR ([T031](T031-pdf-ocr.md), [T074](T074-embedded-image-ocr.md)) with the same limits: English-only OCR and a 5-minute OCR budget per file ([P04](../prd/P04-file-reading.md) R13, R14).
3. Store the page text where [T075](T075-archive-storage.md) Q1 decides, and index it with the `simple` text-search configuration ([T043](T043-full-text-index.md)).
4. Don't build new extractors. If an archive file needs behaviour the existing extractors don't have, stop and ask the owner.
5. Test with synthetic archive files of each allowed type ([T077](T077-archive-import.md) Q2).

## Acceptance criteria

- [x] Each allowed file type (synthetic files) produces page text and a full-text index hit (test). A synthetic folder with a PDF, a scanned PDF, PPTX, DOCX, XLSX, TXT, MD, CSV, a code file, PNG, JPG and ZIP, plus an identical copy, is imported and processed; every file is `ready` and found by its own word, the copy as its own entry: `tests/integration/test_archive_processing.py::test_every_accepted_type_is_read_and_searchable`. Every accepted type has an existing extractor: `test_every_accepted_type_has_an_existing_extractor`. The search query (`giu_cms_mcp.store.archive_search`, `simple` configuration on `file_pages.tsv`) ranks the best page first and composes: `test_matches_carry_the_entry_mapping_and_best_page_first`.
- [x] A scanned PDF in the archive is OCR'd in English within the 5-minute per-file budget (test). Its scanned page is OCR'd and found: `test_every_accepted_type_is_read_and_searchable`; OCR past the time limit fails the archive file and leaves it out of search: `test_archive_ocr_past_the_time_limit_is_stopped`. The archive uses the same `handle_ocr` and `OCR_TIMEOUT_SECONDS` (5 minutes) as CMS files ([T031](T031-pdf-ocr.md)).
- [x] Archive processing runs only in the worker and makes no CMS request (test). Both processing tests run with every CMS client call and HTTP request failing and recorded (`no_cms`, `tests/integration/conftest.py`), and assert none was made. The worker loads no CMS, auth or `requests` module: `tests/unit/test_worker_isolation.py`.

No migration was needed: archive page text is in `file_pages`, already indexed by `file_pages.tsv` (migration `0013`). [T080](T080-archive-duplicate-hiding.md) and [T081](T081-search-archive-tool.md) build on `archive_page_matches` ([data-model: student archive](../engineering/data-model.md#student-archive)).

## Blockers

None. The questions it waited for were answered on 2026-12-19.

## Open questions

The owner described the difference from [T030](T030-pdf-text-extraction.md)–[T036](T036-zip-inner-files.md) and [T074](T074-embedded-image-ocr.md) on 2026-12-19: the archive goes through the same pipeline; only the source differs (an admin import instead of a CMS download by `web`). This task connects archive files to the existing extractors and doesn't build new ones.

None.
