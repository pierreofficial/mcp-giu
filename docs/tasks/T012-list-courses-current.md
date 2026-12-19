---
id: T012
title: list_courses for the current season
status: In Review
milestone: M1
related_prds: [P02]
related_decisions: [D01]
depends_on: [T011]
pr: https://github.com/pierreofficial/mcp-giu/pull/101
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

- [x] `list_courses` returns the live courses in dev mode. Evidence: on 2026-12-19, with the developer's account from `.env`, `create_dev_server` and an in-process MCP client listed the tools (`["list_courses"]`) and called `list_courses`: no error, heading `## Current courses (seasonId: 70)`, 6 course rows with numeric course IDs, all active. One CMS login; only the counts were printed.
- [x] Parser tests pass on synthetic fixtures, including `layout_changed`. Evidence: `tests/unit/parsers/test_home.py` (12 tests) passes on the hand-written fixtures in `tests/fixtures/cms/home/` (`normal`, `empty`, `edge` with a dropped course, Arabic text, a pipe in a name and another column order, and `layout_changed` without the SeasonId column, which raises `LayoutChanged`), plus `does_not_exist` (raises `NotFound`) and seven broken-structure variants that raise `LayoutChanged`.
- [x] A wrong password gives one 401 and a clear message. Evidence: `tests/unit/test_courses_tool.py::test_wrong_password_is_one_401_and_a_clear_message` calls `list_courses` twice through dev mode with a wrong password on `FakeCms`: one NTLM login attempt, no request on the second call, and both results are `**Error `auth_invalid`:** The CMS rejected your university username or password, ...` without the username or the password. Not tried live, to avoid counting toward the account lockout.

## Blockers

None.

## Open questions

None.
