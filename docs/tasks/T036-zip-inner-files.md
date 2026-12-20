---
id: T036
title: ZIP listing and inner files
status: Done
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T030, T032, T033, T034, T035]
pr: "https://github.com/pierreofficial/mcp-giu/pull/128"
issue: 37
---

# T036: ZIP listing and inner files

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow), [data-model: file_pages](../engineering/data-model.md#file_pages)  
**Depends on:** [T030](T030-pdf-text-extraction.md), [T032](T032-pptx-extraction.md), [T033](T033-docx-extraction.md), [T034](T034-xlsx-extraction.md), [T035](T035-plain-text-and-image-files.md)

## What

Worker `extract` handler for ZIP: a file listing, and each inner file extracted by its own type, stored under its `inner_path`.

## Why

ZIP files are in scope, including their inner files ([P04](../prd/P04-file-reading.md)).

## How

1. Use `zipfile` to list entries; reject paths that escape the archive.
2. Dispatch each supported inner file to its extractor with `inner_path` set.
3. Apply the download size limit from [T029](T029-file-download-in-web.md) to the uncompressed total as well.
4. Test with a generated ZIP holding a PDF, a DOCX and a text file.

## Acceptance criteria

- [x] The listing is returned. A ZIP's own pages (`inner_path = ''`) hold a Markdown table of its files: path, unpacked size, page count and status (`read`, `unsupported file type`, `not read: <reason>` or `unreadable: <error>`), split into pages of about 3,000 characters (`PAGE_CHARS`). `tests/unit/test_extract_zip.py::test_listing_and_each_inner_file_by_its_own_type` and `tests/integration/test_extract_job.py::test_zip_yields_a_listing_and_each_inner_file_by_its_inner_path`.
- [x] Each supported inner file is readable by `inner_path` (test). A generated ZIP with a PDF, a DOCX, a text file and a PNG yields `file_pages` rows under `lab5/manual.pdf` (2 pages), `lab5/spec.docx`, `lab5/notes.txt` and `lab5/plot.png` (its page image copied to `inner/<sha256>.png`); `read_member` returns an inner file's bytes from the kept ZIP. A scanned PDF inside a ZIP is OCR'd: `test_ocr_job_fills_in_the_scanned_pages_of_a_pdf_inside_a_zip`.
- [x] Path-traversal entries are rejected (test). `../`, `a/../../`, `/abs`, `C:/`, `C:x`, the same with `\`, UNC paths and names with control characters are listed as `not read: unsafe path` and can't be read with `read_member`: `test_path_traversal_entries_are_rejected` (9 cases) and the integration test above.

## Decisions

- **Size limit.** `giu_cms_mcp/limits.py` holds `MAX_FILE_BYTES` (100 MB), for [T029](T029-file-download-in-web.md)'s download limit too. A ZIP whose entries add up to more than that unpacked (declared sizes) is refused as a whole. No inner file is read past its declared size, and its checksum is verified, so the declared sizes can be trusted; there is no separate per-entry limit (an inner file counts like a download).
- **Zip-bomb guards.** At most 2,000 entries, else the ZIP is refused. An entry over 1 MB unpacked that is compressed more than 100 times is listed as `not read: compressed too much to be safe`. Nothing is unpacked to disk; inner files are read into memory one at a time.
- **Nested ZIPs** are listed (`not read: ZIP inside a ZIP, not opened`) but not opened: one level only.
- **Unsafe, encrypted and odd entries.** Backslashes are read as folder separators first, so `..\` tricks are caught. Symbolic links (Unix mode in the external attributes), encrypted entries and a second entry with the same path are listed but not read. Folders and macOS `__MACOSX/` entries are not listed.
- **Names.** Names without the UTF-8 flag are read as UTF-8 when valid (most tools today), else as code page 437 (the ZIP default). `.` and empty parts are dropped, so `./a//b.txt` is `a/b.txt`.
- **Inner files that fail.** An inner file whose extractor raises `ExtractError` (damaged, password-protected) is listed as `unreadable: <error>` and the rest of the ZIP is read; any other error fails the job.
- **Inner images.** A PNG or JPG inside a ZIP is copied once to `inner/<sha256>.<ext>` on the volume and set as its page's `image_path` (the volume only takes simple names, and the same image is kept once).
- **OCR.** The `ocr` job reads each PDF inside the ZIP again from the kept original by its `inner_path`; one child process with one 5-minute budget covers all the file's pages, as for a PDF.
- **`page_count`** of a ZIP is the number of its listing pages, as `page_count` only counts the file's own pages.

## Blockers

None.

## Open questions

None.
