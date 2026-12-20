---
id: T020
title: get_course tool
status: Done
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T015, T017, T018, T019]
pr: "https://github.com/pierreofficial/mcp-giu/pull/120"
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
2. Videos are returned as links only and are never downloaded. Live data showed CMS videos are mp4/mkv/wmv files under `/Uploads/`, not Dacast links (see [cms-reference](../engineering/cms-reference.md)), so the link is the item's `video_url`, made absolute.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] `get_course` returns announcements then weeks and items with `contentId`s (tests). Evidence: `tests/unit/test_courses_tool.py::test_get_course_returns_announcements_then_weeks_and_items` checks the full output for the `normal` fixture: heading, `### Announcements` (T018 Markdown), then one `### Week YYYY-MM-DD` per week with its announcement, description and items (number, title, type, file type and name, description, video link, links, `contentId`). `test_format_course_edge_cases` covers no weeks, empty weeks, unsafe description starts and dropped `javascript:` links. Live (2026-12-20, developer account, counts only): all 34 non-dropped courses in 5 seasons returned without error, 409 weeks, 1658 items with `contentId`, 195 video links (all `/Uploads/`), 20 external links; largest reply 23,723 characters, median 6,671.
- [x] Works for a previous-season course. Evidence: `test_get_course_opens_a_previous_season_course` opens a season-65 course by code (no season: the reply names the latest season with it), by `courseId` + `seasonId` and by partial name + `"65"`, and checks the page request is `?id=2501&sid=65`. Live: every previous-season course of the developer's account opened, and a call without `season` named the chosen season.
- [x] Not found and layout-changed errors are formatted correctly. Evidence: `test_get_course_page_not_found` (the CMS "does not exist" page gives `not_found` naming the course and season, with the `list_courses(season="all")` hint); `test_get_course_layout_changed` (a changed page, or a page for another course or season than asked, gives `layout_changed`); `test_get_course_unresolved_course_reads_no_course_page` (dropped, ambiguous and not-in-season courses fail before any course page request); `test_get_course_wrong_password_is_auth_invalid`. Live: the 3 dropped courses gave `not_found` ("matches only courses you dropped").

## Blockers

None.

## Open questions

- Videos (answered by the owner, 2026-12-20): video items stay link-only and are never downloaded; the PRDs, D07 and design-system now say so ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).
- Chunking (P02 R10): design-system sets no chunk size for `get_course`. The largest live reply was about 24k characters, so the tool returns the whole course for now.
