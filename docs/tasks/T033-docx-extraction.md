---
id: T033
title: Word text extraction
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D07]
depends_on: [T027, T028]
pr: "https://github.com/pierreofficial/mcp-giu/pull/119"
issue: 34
---

# T033: Word text extraction

**Related:** [P04](../prd/P04-file-reading.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Engineering:** [architecture: file reading flow](../engineering/architecture.md#file-reading-flow)  
**Depends on:** [T027](T027-job-table-and-worker.md), [T028](T028-file-store-tables.md)

## What

Worker `extract` handler for DOCX: headings, paragraphs and tables in document order.

## Why

Lab manuals and assignments are often Word files ([P04](../prd/P04-file-reading.md)).

## How

1. Use `python-docx`, keep document order, render tables as Markdown.
2. Record embedded images so `view_page` can return them.
3. Test with a small generated DOCX.

## Acceptance criteria

- [x] A generated DOCX returns headings, paragraphs and a table in order. Evidence: `test_headings_paragraphs_and_tables_in_document_order` (unit) and `test_docx_yields_its_text_in_order_and_flags_pictures` (integration, `file_pages` row). Word has no fixed pages, so the text is split into pages of about 3,000 characters between blocks, a heading staying with its text: `test_long_documents_are_split_between_blocks_keeping_headings_with_their_text`.
- [x] Embedded images are recorded. Evidence: pages with pictures (in paragraphs or table cells) set `has_images`, and `docx_page_images` returns a page's pictures from the kept original for `view_page` (D12): `test_pages_with_pictures_are_flagged_and_their_pictures_returned` (unit) and `test_docx_yields_its_text_in_order_and_flags_pictures` (integration).

## Blockers

None.

## Open questions

None.
