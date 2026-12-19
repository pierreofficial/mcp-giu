---
id: T018
title: Announcements block to Markdown
status: In Progress
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T017]
pr: ""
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

- [ ] The office-hours fixture comes out as a Markdown table.
- [ ] Links and emphasis are kept.
- [ ] An empty block is reported as "no announcements".

## Blockers

None.

## Open questions

None.
