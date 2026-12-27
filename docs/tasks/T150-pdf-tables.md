---
id: T150
title: Tables in PDFs reach the AI as tables
status: In Review
milestone: M10
related_prds: [P04, P10]
related_decisions: [D07, D14]
depends_on: [T144]
pr: "https://github.com/pierreofficial/mcp-giu/pull/374"
issue: 372
---

# T150: Tables in PDFs reach the AI as tables

**Related:** [P04](../prd/P04-file-reading.md) (R2), [P10](../prd/P10-file-reading-quality.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 4)  
**Engineering:** [design-system: pages and slides](../engineering/design-system.md#pages-and-slides), [operations: files read again](../engineering/operations.md#files-read-again-after-an-extraction-change), [reading benchmark](../engineering/reading-benchmark.md#tables-in-pdfs-as-markdown-tables-t150-before-and-after)  
**Depends on:** [T144](T144-complete-file-reading.md)

## What

A table drawn with lines in a PDF arrives as a Markdown table, in its place in the page's text. The rest of the page doesn't change.

## Why

Owner request. A PDF only draws lines and puts words between them, so a table arrived as loose words and the assistant had to guess which value belongs to which row and column.

## How

1. **Cheap check** (`table_lines` in `extract/tables.py`): the lines and boxes the page draws decide whether it may hold a table. The page's words are only read when it may.
2. **Finding a table:** its cells come from level and upright lines or filled cells. With level lines only, the columns are the gaps between the texts.
3. **Only sure tables:** a table must hold exactly the words it replaces, and its rows, columns, labels and neighbours must fit. Anything doubtful keeps today's text.
4. **Limits:** the number of lines, cells and words per page is limited, and a file stops looking for tables after 10 seconds. A page over a limit, or with an error, keeps its text. `pdf_tables_failed` counts the pages of an error or the time limit.
5. **Stored files:** `EXTRACTION_VERSION` is 2, so the worker reads stored files again when it is idle ([T144](T144-complete-file-reading.md)).
6. **Outlines:** a page that starts with a table is named by the table's header cells, without the table marks (`tools/outline.py`).

## Acceptance criteria

- [x] A real table arrives as a Markdown table at its place in the reading order, and its words aren't repeated (`tests/unit/test_extract_tables.py`).
- [x] No word is lost, added or changed; a doubtful table keeps the plain text (same tests, and 7,036 pages of public files).
- [x] A page usually costs about 1 ms more (median 7.7 to 8.8 ms), and the work per page and the time per file are limited.
- [x] Stored files are read again in the background, stay readable meanwhile, and keep their page numbers and search, also for words inside a table (`tests/integration/test_reextract.py`).
- [x] Quality, time and tokens are measured before and after, on pages the rules weren't written on.

## Blockers

None.

## Results

Details and limits are in the [reading benchmark](../engineering/reading-benchmark.md#tables-in-pdfs-as-markdown-tables-t150-before-and-after).

| | Before | After |
|---|---|---|
| Pages with a word lost, added or changed (6,232 pages) | – | 0 |
| Real tables found, 135 labelled pages (78 tables) | 0 | 47 |
| Tables found in 14 unseen files, and how many weren't a table | – | 146, 1 |
| Time per file, p50 / p95 | 0.35 / 5.01 s | 0.46 / 5.09 s |
| Tokens, all files | 3,661,820 | 3,692,580 (+0.8%) |
| Right answers to row and column questions, a small model | 79% | 90% |

- **Missed:** tables without lines, most tables with only shaded rows, tables in figures, and tables on turned pages. They keep today's text.
- **Still imperfect:** some long labels are written on two rows, some titles or footnotes become a row, and a merged cell's text is only in its first cell. In rare cases a drawing with a grid becomes a small table.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Use PyMuPDF's `find_tables`? | Answered (2026-12-27) | No. It took boxes on slides for tables, dropped letters and was slower. |
| Q2 | Read tables without lines too? | Answered (2026-12-27) | Not now. Their columns can only be guessed, and a wrong table is worse than a missed one. |
| Q3 | How many tables in the real course files are found? | Open | Not measured: only public files were read. The files read again after the deploy will show it. |
