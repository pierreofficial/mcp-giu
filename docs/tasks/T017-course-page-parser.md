---
id: T017
title: Course page parser: weeks and items
status: Done
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T014]
pr: https://github.com/pierreofficial/mcp-giu/pull/108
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
3. Extract file URLs (`/Uploads/...`) and video links for each item.
4. The announcements block is converted in [T018](T018-announcements-to-markdown.md).

## Acceptance criteria

- [x] Weeks and items parse from the synthetic fixtures. Evidence: `tests/unit/parsers/test_course_page.py` (21 tests). The `normal` fixture checks the exact `CoursePage`: two weeks newest first, a PDF, a ZIP, a VoD item (`video_url`, no `file_url`), an item with no file but two description links, `seen` yes/no, and the raw announcements HTML with its table. `edge` covers Arabic text, a long title with ` - `, `(Assignment )`, an old `GUC_` file under another course's path, a download link outside `/Uploads/`, a missing seen mark, block spacing in descriptions, and a week without content. `empty` is a course without weeks. The CMS error page (`does_not_exist`, `unhandled_exception`) is `NotFound`.
- [x] Missing required elements raise `LayoutChanged`. Evidence: the `layout_changed` fixture (a week heading without its date) and 13 broken structures of `normal`: no hidden course ID, a non-numeric season ID, a label for another course or without the `(|CODE|) Name (ID)` shape, no announcements block, a week count that doesn't match the weeks, cards outside any week, an impossible date, a missing Description label, an item without its number or type, a download link for another item, and a missing video button.
- [x] Live check: all current and previous-season courses parse (with the live-cms-testing skill). Evidence (2026-12-20, one login, 2 s between pages, counts only): 5 seasons and 37 courses from `ViewAllCourseStn.aspx`. All 34 active courses parse (6 current and 28 previous) with 0 `LayoutChanged`; the 3 dropped (`Canceled`) courses return the CMS error page, so `NotFound`. That's 409 weeks (2 without content, 64 with an announcement) and 1658 items: 1444 files, 195 videos (all `/Uploads/` MP4, MKV or WMV files), 19 with neither, and 20 with external links. Content IDs are unique on each page. Course ID, code and name match `ViewAllCourseStn.aspx` on all 34 pages, `Labeltotalweeks` matches the week count on all 34, and the weeks are newest first on all 34. There are no Dacast IDs: videos are `/Uploads/` files, returned as links only ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md), amended 2026-12-20).

## Blockers

None.

## Open questions

None.
