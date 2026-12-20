---
id: T047
title: Home page unseen-content parser
status: In Review
milestone: M5
related_prds: [P03]
related_decisions: [D01]
depends_on: [T013, T014]
pr: "https://github.com/pierreofficial/mcp-giu/pull/155"
issue: 48
---

# T047: Home page unseen-content parser

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: unseen content](../engineering/cms-reference.md#unseen-content-homepagestnaspx)  
**Depends on:** [T013](T013-live-smoke-test.md), [T014](T014-error-page-detection.md)

## What

Document the markup of the home page's unseen-content list and write its parser.

## Why

`overview` shows unseen content from the home page; its markup isn't documented yet ([cms-reference](../engineering/cms-reference.md#open-items)).

## How

1. Inspect the home page with the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md). Reading must not mark anything seen.
2. Document the selectors in cms-reference and close the open item.
3. Write the parser and synthetic fixtures with the add-cms-parser skill.

## Acceptance criteria

- [x] cms-reference documents the unseen list and the open item is closed. Evidence: the new [Unseen content](../engineering/cms-reference.md#unseen-content-homepagestnaspx) section (card, both tables, columns, the `unseen / total` meaning, the 15-item cap, no content IDs, what wasn't seen live) from a read-only check on 2026-12-20 (three GETs: the home page and two course pages, structure and counts only). The open item is removed from [open items](../engineering/cms-reference.md#open-items) and the P03 open question is moved to "Decided".
- [x] The parser passes on synthetic fixtures, including `layout_changed`. Evidence: `tests/unit/parsers/test_home.py` parses the synthetic `home/unseen_normal` (3 courses, 4 items, newest first), `unseen_empty` (tabs without tables), `unseen_edge` (0 unseen, Arabic, pipes and parentheses, a trailing space, an empty Teacher, `ctl00_` IDs, other column order), the no-courses `empty` page and `unseen_layout_changed` (`LayoutChanged`), plus the CMS error page (`NotFound`) and 15 structure breaks (`LayoutChanged`). The course-list tests still pass.
- [x] No request marks content seen (allow-list test). Evidence: the page has no `senddata1`, `Goajax2`, PageMethods or signalr, and `parse_unseen` reads the same single GET as the course list. `tests/unit/test_cms_allow_list.py` now also blocks `HomePageStn.aspx/senddata1` (POST) and `HomePageStn.aspx?op=senddata1` (GET), including over any allow rule.

## Decisions

- **One parser module per page.** `parse_unseen` is in `parsers/home.py` next to `parse_current_courses` and returns `UnseenContent(courses, latest)`: per-course `CourseUnseen(course_code, course_name, course_id, unseen, total)`, and the latest items `UnseenItem(course_code, course_name, course_id, title, type, posted_at, teacher)` in the CMS's order.
- **Empty state (not seen live).** ASP.NET leaves an empty GridView out, so a missing table is read as no rows only when its tab is there with no table in it, or when the student has no current courses. A missing tab while the student has courses, another table in the tab, latest items without the counts table, unseen counts without the latest-items table, or `unseen > total` is `LayoutChanged`. This is the safest reading; a live empty page may refine it.
- **`latest` is capped by the CMS** at the last 15 unseen items and has no content ID or week. [T048](T048-overview-tool.md) matches an item to its course page by course ID and title (the course page title without its `{n} - ` prefix), and takes complete unseen lists from the course pages' `data-seen="no"`.
- **Type** keeps the CMS text without surrounding spaces (`Assignment ` becomes `Assignment`), like the course page. **Teacher** is the staff account name as given; an empty cell is kept as `""`, like the notification poster. **Date** is a naive `datetime` in CMS local time.

## Blockers

None.

## Open questions

None.
