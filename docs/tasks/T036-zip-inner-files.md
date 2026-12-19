---
id: T036
title: ZIP listing and inner files
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T030, T032, T033, T034, T035]
pr: ""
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

- [ ] The listing is returned.
- [ ] Each supported inner file is readable by `inner_path` (test).
- [ ] Path-traversal entries are rejected (test).

## Blockers

None.

## Open questions

None.
