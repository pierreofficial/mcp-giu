---
id: T021
title: get_announcements tool
status: Done
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T018, T019, T015]
pr: https://github.com/pierreofficial/mcp-giu/pull/123
issue: 22
---

# T021: get_announcements tool

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [design-system: mcp tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T018](T018-announcements-to-markdown.md), [T019](T019-course-argument-resolution.md), [T015](T015-tool-output-helpers.md)

## What

Add `get_announcements(course?, season?)`: every current course's announcements section in one call (or one course), as Markdown. Empty sections are listed as "no announcements". Change tracking is added in [T045](T045-announcement-change-tracking.md).

## Why

Students ask "what did my courses announce?" across all courses ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Fetch each current course page (or one), reuse the parser and converter.
2. Respect the rate limiter; one section per course with a heading.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [x] All current courses are returned in one call (test with several fixtures). Evidence: `tests/unit/test_announcements_tool.py::test_returns_every_current_course_in_one_call` serves both current courses (2617 with the `announcements/normal` fixture, 2618 with `announcements/edge`) and checks one call returns both sections, in order, after exactly one all-courses request and one request per course page. `test_empty_section_says_no_announcements_and_dropped_courses_are_skipped` checks a dropped course's page isn't requested, and `test_one_failing_course_is_shown_inline_and_the_others_returned` checks that one unreadable course doesn't hide the others.
- [x] Empty sections say "no announcements". Evidence: the `announcements/empty` fixture gives `_No announcements._` (the shared `NO_ANNOUNCEMENTS` wording) under its course heading, in `test_empty_section_says_no_announcements_and_dropped_courses_are_skipped` and `test_one_course_in_an_older_season_carries_the_season_note`.
- [x] Tables in announcements stay tables. Evidence: the TA office-hours table (`| TA | Day | Time | Room |`) and the Arabic fixture's slots table come out as Markdown tables in `test_returns_every_current_course_in_one_call` and `test_one_course_returns_only_that_course`.

## Blockers

None.

## Open questions

None.
