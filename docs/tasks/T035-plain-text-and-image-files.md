---
id: T035
title: Text, code and image files
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: ""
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

- [ ] A text file returns its content as-is.
- [ ] A PNG is available through `view_page`.
- [ ] A file with an unknown encoding doesn't crash the worker.

## Blockers

None.

## Open questions

None.
