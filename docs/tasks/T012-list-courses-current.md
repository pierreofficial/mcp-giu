---
id: T012
title: list_courses for the current season
status: In Progress
milestone: M1
related_prds: [P02]
related_decisions: [D01]
depends_on: [T011]
pr: ""
issue: 13
---

# T012: list_courses for the current season

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: course list sidebar and homepagestnaspx](../engineering/cms-reference.md#course-list-sidebar-and-homepagestnaspx)  
**Depends on:** [T011](T011-stdio-dev-mode.md)

## What

Parse the student's current courses and expose `list_courses` (default `season: current`), returning code, name, courseId, seasonId and active.

## Why

`list_courses` is the M1 milestone check: it proves the whole chain (env credentials, NTLM, allow-list, session, parser, tool) works live.

## How

1. Write the course-list parser with the [add-cms-parser skill](../../.github/skills/add-cms-parser/SKILL.md).
2. Determine how to read the current season ID (sidebar links or `ViewAllCourseStn.aspx` "Active") and close that item in [cms-reference](../engineering/cms-reference.md#open-items).
3. Add the tool with the [add-mcp-tool skill](../../.github/skills/add-mcp-tool/SKILL.md). Previous seasons come in [T016](T016-all-courses-previous-seasons.md).

## Acceptance criteria

- [ ] `list_courses` returns the live courses in dev mode.
- [ ] Parser tests pass on synthetic fixtures, including `layout_changed`.
- [ ] A wrong password gives one 401 and a clear message.

## Blockers

None.

## Open questions

None.
