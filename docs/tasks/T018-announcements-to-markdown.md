---
id: T018
title: Announcements block to Markdown
status: In Review
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T017]
pr: https://github.com/pierreofficial/mcp-giu/pull/113
issue: 19
---

# T018: Announcements block to Markdown

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: course page courseviewstnaspx](../engineering/cms-reference.md#course-page-courseviewstnaspx)  
**Depends on:** [T017](T017-course-page-parser.md)

## What

Convert the free-form announcements block at the top of a course page to Markdown **as-is**, keeping tables as tables, links and emphasis.

## Why

Announcements hold quizzes, deadlines, office hours and evaluation slots; the AI interprets them, so nothing must be lost ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Convert the HTML fragment to Markdown: headings, paragraphs, lists, links, bold/italic, tables.
2. Do not summarise or reorder.
3. Synthetic fixtures: a TA office-hours table, a quiz date, links, Arabic text, an empty block.

## Acceptance criteria

- [x] The office-hours fixture comes out as a Markdown table. Evidence: `tests/unit/parsers/test_announcements.py::test_normal_keeps_headings_emphasis_links_lists_and_the_office_hours_table` (exact Markdown of the synthetic `announcements/normal.html`, a 4-column TA office-hours table) and `test_spanned_cells_are_filled_and_cell_breaks_joined` (`rowspan`, `colspan`, `<br>` in cells). End to end, the course page `normal` fixture's announcements table becomes a Markdown table. Live (2026-12-20, one login, 6 current courses, counts only): all 6 blocks convert, the 3 source tables become 3 Markdown tables, and no word character is lost (1888 of 1888).
- [x] Links and emphasis are kept. Evidence: `normal` keeps `**`/`*`, an external link and a relative `/Uploads/` link made absolute; `edge` covers bold from inline `style`, the Google Docs `font-weight:normal` wrapper, a relative `CourseViewStn.aspx` link, nested lists, bare links, `mailto:` and an `iframe`. Safety: 13 parametrized cases (`javascript:` in several spellings, `vbscript:`, `data:`, link-breaking `)` and `]`, event handlers, `<svg><script>`, escaped HTML text) never pass HTML or an unsafe target through; text that would start a heading or list is escaped. Live: 0 unescaped `<` outside autolinks.
- [x] An empty block is reported as "no announcements". Evidence: `test_empty_block_reports_no_announcements` (`""`, whitespace, and `announcements/empty.html` with `&nbsp;`, `<br>`, a comment and an empty `div`) and `test_empty_course_page_block_reports_no_announcements` all give `NO_ANNOUNCEMENTS` (`_No announcements._`). Live: 2 of the 6 blocks were empty.

## Blockers

None.

## Open questions

- Live, the 6 blocks had 12 `<a href>` and gave 7 Markdown links; the text was all kept. The other 5 were not categorised (one login only). Likely causes: `#` or empty targets, non-web schemes, or links inside the 2 `<pre>` blocks, which become code blocks and keep only their text. Check on the next live run.
