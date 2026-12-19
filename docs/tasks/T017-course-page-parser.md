---
id: T017
title: Course page parser: weeks and items
status: Ready
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T014]
pr: ""
issue: 18
---

# T017: Course page parser: weeks and items

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: course page courseviewstnaspx](../engineering/cms-reference.md#course-page-courseviewstnaspx)  
**Depends on:** [T014](T014-error-page-detection.md)

## What

Parse `CourseViewStn.aspx` into weeks and items: number, title, type, description, file name and type, `contentId`, and video links.

## Why

`get_course`, `read_file` and linking all depend on the course structure ([P02](../prd/P02-courses-and-content.md)).

## How

1. Follow the selectors in [cms-reference](../engineering/cms-reference.md#course-page-courseviewstnaspx).
2. Use the add-cms-parser skill: synthetic fixtures (normal, empty, edge, does-not-exist, layout-changed).
3. Extract file URLs (`/Uploads/...`) and Dacast video links for each item.
4. The announcements block is converted in [T018](T018-announcements-to-markdown.md).

## Acceptance criteria

- [ ] Weeks and items parse from the synthetic fixtures.
- [ ] Missing required elements raise `LayoutChanged`.
- [ ] Live check: all current and previous-season courses parse (with the live-cms-testing skill).

## Blockers

None.

## Open questions

None.
