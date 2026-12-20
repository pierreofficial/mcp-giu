---
id: T021
title: get_announcements tool
status: In Progress
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T018, T019, T015]
pr: ""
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

- [ ] All current courses are returned in one call (test with several fixtures).
- [ ] Empty sections say "no announcements".
- [ ] Tables in announcements stay tables.

## Blockers

None.

## Open questions

None.
