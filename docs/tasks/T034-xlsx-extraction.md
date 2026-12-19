---
id: T034
title: Excel extraction
status: Ready
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: ""
issue: 35
---

# T034: Excel extraction

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker `extract` handler for XLSX: each sheet as a Markdown table with its name.

## Why

Grade sheets and schedules are shared as Excel files ([P04](../prd/P04-file-reading.md)).

## How

1. Use `openpyxl` in read-only mode with cached values.
2. One section per sheet, as a Markdown table.
3. Test with a small generated XLSX.

## Acceptance criteria

- [ ] A generated XLSX with two sheets returns two named Markdown tables.

## Blockers

None.

## Open questions

None.
