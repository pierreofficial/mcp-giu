---
id: T035
title: Text, code and image files
status: Done
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: "https://github.com/pierreofficial/mcp-giu/pull/124"
issue: 36
---

# T035: Text, code and image files

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker handling for code, `.txt` and `.csv` files (text as-is) and PNG/JPG (stored so they are returned as images).

## Why

Completes the file-type table in the plan ([P04](../prd/P04-file-reading.md)).

## How

1. Decode text files safely (unknown encodings must not crash).
2. Store images on the volume and point `image_path` at them.
3. Tests with small generated files.

## Acceptance criteria

- [x] A text file returns its content as-is. Evidence: `test_text_file_yields_its_content_as_is` (integration, `file_pages` row of a `.py` file), `test_code_is_returned_as_is_with_its_indentation` and `test_csv_is_returned_as_is` (unit). Only line endings become `\n` and blank lines around a page are dropped; a long file is split between lines into pages of about 3,000 characters: `test_long_text_is_split_between_lines`, `test_a_line_longer_than_a_page_is_cut`. Handled extensions: `TEXT_EXTENSIONS` in `extract/text.py`.
- [x] A PNG is available through `view_page`. Evidence: `test_image_file_page_points_at_the_kept_original[png]` and `[jpg]` (integration): the file's one page row has `has_images` and `image_path` set to the kept original, which exists on the volume with the same bytes. `view_page` itself is [T040](T040-view-page-tool.md); it returns the file at `image_path`. A file that is not a PNG or JPG gives a clear error: `test_a_file_that_is_not_an_image_raises_a_clear_error`.
- [x] A file with an unknown encoding doesn't crash the worker. Evidence: `test_text_file_in_an_unknown_encoding_is_read` (integration, Windows-1252 with an undefined byte: the file is `ready`), `test_unicode_encodings_are_decoded`, `test_utf16_without_a_byte_order_mark_is_decoded` and `test_unknown_8_bit_encoding_falls_back_to_windows_1252` (unit). Binary data marks the file `failed` with a clear message instead: `test_binary_data_raises_a_clear_error` and `test_failed_extraction_marks_the_job_and_the_file_failed`.

## Blockers

None.

## Open questions

None.
