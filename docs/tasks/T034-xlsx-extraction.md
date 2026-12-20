---
id: T034
title: Excel extraction
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: "https://github.com/pierreofficial/mcp-giu/pull/122"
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

- [x] A generated XLSX with two sheets returns two named Markdown tables. Evidence: `test_each_sheet_is_a_named_markdown_table` (unit) and `test_xlsx_yields_one_page_row_per_sheet` (integration, `file_pages` rows). Each sheet starts a page under `# Sheet: <name>`; a sheet longer than about 3,000 characters is split between rows, repeating the header row: `test_long_sheets_are_split_between_rows_repeating_the_header`. Empty and hidden sheets, merged cells, dates, numbers and percentages: `test_empty_and_hidden_sheets_are_marked`, `test_merged_cells_repeat_their_value_and_empty_rows_and_columns_are_dropped`, `test_values_are_written_as_excel_shows_them`. Encrypted and old `.xls` files raise a clear error: `test_password_protected_and_old_xls_files_raise_a_clear_error`.

## Blockers

None.

## Open questions

None.
