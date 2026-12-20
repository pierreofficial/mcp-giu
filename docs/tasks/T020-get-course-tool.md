---
id: T020
title: get_course tool
status: In Progress
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T015, T017, T018, T019]
pr: ""
issue: 21
---

# T020: get_course tool

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [design-system: mcp tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T015](T015-tool-output-helpers.md), [T017](T017-course-page-parser.md), [T018](T018-announcements-to-markdown.md), [T019](T019-course-argument-resolution.md)

## What

Add `get_course(course, season?)`: announcements as Markdown first, then weeks → items with `contentId`.

## Why

This is the main way the AI sees a course ([P02](../prd/P02-courses-and-content.md)).

## How

1. Resolve the course ([T019](T019-course-argument-resolution.md)), fetch the page, parse, format with the output helpers.
2. Videos are returned as their Dacast links only.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] `get_course` returns announcements then weeks and items with `contentId`s (tests).
- [ ] Works for a previous-season course.
- [ ] Not found and layout-changed errors are formatted correctly.

## Blockers

None.

## Open questions

None.
