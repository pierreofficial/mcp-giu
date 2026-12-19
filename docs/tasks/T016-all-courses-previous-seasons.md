---
id: T016
title: Previous seasons in list_courses
status: In Review
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T012]
pr: https://github.com/pierreofficial/mcp-giu/pull/104
issue: 17
---

# T016: Previous seasons in list_courses

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: all courses viewallcoursestnaspx](../engineering/cms-reference.md#all-courses-viewallcoursestnaspx)  
**Depends on:** [T012](T012-list-courses-current.md)

## What

Parse `ViewAllCourseStn.aspx` and extend `list_courses` with `season: all` and `season: <id>`.

## Why

Students need current **and previous** seasons ([P02](../prd/P02-courses-and-content.md)).

## How

1. Write the all-courses parser (Name, Active, ID, SeasonId columns) with the add-cms-parser skill.
2. Extend `list_courses`: `current` (default), `all`, or a season ID.
3. Previous-season course pages open with `CourseViewStn.aspx?id=&sid=` (no postback).

## Acceptance criteria

- [x] `list_courses(season="all")` lists current and previous courses. Evidence: `test_season_all_lists_every_season_newest_first` checks the exact output for three seasons (heading `## All courses (3 seasons, 5 courses)`, one `###` heading per season with its title and `seasonId`, the current one marked, then the course table with the Active column), and `test_season_all_edge_cases` / `test_season_all_without_courses` cover a season without a title or rows and a student without courses. Live (dev mode, one login, 2026-12-20): 5 seasons and 37 courses, newest first in title order, exactly one marked current and it matches the home page's season.
- [x] `list_courses(season=<id>)` filters to that season. Evidence: `test_season_id_lists_that_season_only` (`65` and `"65"`), `test_unknown_season_id_is_not_found` and `test_invalid_season_is_not_found_without_a_request` (`not_found` that points to `list_courses(season="all")`). `season="current"` still reads the home page with unchanged output (`test_season_current_is_the_default_and_reads_the_home_page`). Live: the oldest season's ID lists its 9 courses; season `1` is `not_found`.
- [x] Parser tests pass, including `layout_changed`. Evidence: `tests/unit/parsers/test_all_courses.py` (16 tests): normal, empty, edge and `layout_changed` fixtures, the CMS error page, course links without season tables, and 10 broken structures (no card, malformed header, a row in the wrong season, a repeated season, and more). `Course` and the table parsing moved to `parsers/course_table.py`, shared with `home`; `tests/unit/parsers/test_home.py` passes unchanged. `pytest tests/unit`: 340 passed.

## Blockers

None.

## Open questions

None.
