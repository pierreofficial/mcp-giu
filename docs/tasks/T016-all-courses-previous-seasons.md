---
id: T016
title: Previous seasons in list_courses
status: Ready
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T012]
pr: ""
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

- [ ] `list_courses(season="all")` lists current and previous courses.
- [ ] `list_courses(season=<id>)` filters to that season.
- [ ] Parser tests pass, including `layout_changed`.

## Blockers

None.

## Open questions

None.
