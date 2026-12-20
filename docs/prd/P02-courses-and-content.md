---
id: P02
title: Courses and content
status: Approved
last_updated: 2026-12-19
related_tdrs: [D01, D05, D08]
---

# P02: Courses and content

## Problem

A GIU course page in the CMS is one long HTML page: an announcements block at the top, then one section per week, each with numbered content cards (lecture slides, lab manuals, assignments, projects, other) and file links. Older seasons are reachable only through a separate "all courses" table. An assistant needs this structure as clean data. It needs to know which week a file belongs to, what type it is, and the `contentId` it can pass to `read_file`.

## Users

All students. Previous-season access matters most for students revising for exams or retaking a course.

## User stories

1. As a student, I ask "What courses am I taking this semester?" and get my current courses with their codes and names.
2. As a student, I ask "What did we cover in Week 2026-11-30 of CSEN 401?" and the assistant sees that week's items, their types and descriptions.
3. As a student, I say "Open the Lab 5 manual for Networks" and the assistant finds the right item by partial name and gets its `contentId` to read it ([P04](P04-file-reading.md)).
4. As a student retaking a course, I ask "Show me last season's lecture list for Digital Logic" and the assistant lists the previous season's weeks.
5. As a student, I ask about a course by code (`CSEN 401`), by part of its name ("networks") or by its ID (`2617`), and all three work.
6. As a student, I ask "Is the project spec a PDF or a ZIP?" and the item shows its file name and type. A video item shows its link (an MP4, MKV or WMV file under `/Uploads/`).

## Requirements

| # | Requirement |
|---|---|
| R1 | `list_courses(season?)` returns courses with code, name, `courseId`, `seasonId` and whether the course is active. `season` is `current` (default), `all`, or a season ID |
| R2 | Previous seasons come from the CMS "all courses" table. Their course pages are opened directly by `courseId` and `seasonId` |
| R3 | `get_course(course, season?)` returns the course's announcements as Markdown ([P03](P03-announcements-notifications.md)), then each week (date heading, week announcement and description if present) with its items |
| R4 | Each item has: number, title, type (Lecture slides, Lab manual, Assignment, Project, Other, or as shown), description, file name and file type if there is a file, `contentId`, and the external URL if the item is a link, or the video file's link (MP4, MKV or WMV under `/Uploads/`, never downloaded) if it is a video |
| R5 | The `course` argument accepts a course code (`CSEN 401`), a partial name, or a course ID. An ambiguous match returns the candidates instead of guessing |
| R6 | If the season isn't given, the current season is used. Previous-season courses are reached with `season` (a season ID or `all`); see the open question for courses that are only in previous seasons |
| R7 | A page that doesn't exist (the CMS returns HTTP 200 with a "does not exist" body) is reported as "not found", not as an empty course |
| R8 | Results are cached per user: course list for 24 h, current course pages for 30 min, previous-season course pages for 7 days. `refresh: true` bypasses the cache |
| R9 | A course page fetch also records which file links the student can see. This is the access rule for the shared file cache ([D06](../tdr/D06-shared-file-cache-access-rule.md)) |
| R10 | Long results (a course with many weeks) follow the chunking convention in [design-system](../engineering/design-system.md#chunking) |
| R11 | When no season is given and a course exists in several seasons, or only in previous seasons, the latest season that has it is used, and the reply says which season was chosen |
| R11 | If the course page HTML no longer has the expected structure, the tool returns a clear "the CMS layout changed" error and an alert fires. It never returns an empty course silently |

## Non-goals

- Changing anything in the CMS, including marking items as seen.
- Grades, transcripts, attendance or anything outside course pages (not in scope of the plan).
- Video transcription. Videos are links only.

## Acceptance criteria

- [x] `list_courses` returns the live courses in dev mode (M1).
- [x] `list_courses(season="all")` includes previous seasons with `seasonId` and the active flag.
- [x] Every current and previous-season course of the developer's account parses without errors (M2). Evidence: on 2026-12-20 `get_course` opened all 34 non-dropped courses in 5 seasons without error; the 3 dropped courses can't be opened on the CMS and give `not_found` ([T020](../tasks/T020-get-course-tool.md)).
- [ ] A synthetic course page fixture with weeks, items, a ZIP, a video and an external link parses into the documented structure.
- [ ] A course's code, a unique partial name and its course ID all resolve to the same course; an ambiguous partial name returns the candidates.
- [x] A missing course returns "not found". Evidence: `tests/unit/test_courses_tool.py::test_get_course_page_not_found` and `test_get_course_unresolved_course_reads_no_course_page` ([T020](../tasks/T020-get-course-tool.md)).
- [x] A course found in several seasons resolves to the latest one, and the reply names that season. Evidence: `tests/unit/test_course_arg.py` ([T019](../tasks/T019-course-argument-resolution.md)) and `tests/unit/test_courses_tool.py::test_get_course_opens_a_previous_season_course`, where the `get_course` reply names the chosen season right after the heading ([T020](../tasks/T020-get-course-tool.md)).

## Open questions

None.

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| What `get_course` does when a course matches only in previous seasons, or in several seasons, and no season is given | Use the latest season and say in the reply which season was chosen (R11) |
| What happens when a partial name matches several courses | Return all candidates and let the AI ask the student (R5) |

## Related

- TDRs: [D01](../tdr/D01-http-scraping-with-ntlm.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D08](../tdr/D08-read-only-request-allow-list.md)
- Engineering: [cms-reference](../engineering/cms-reference.md#course-page-courseviewstnaspx), [design-system](../engineering/design-system.md#mcp-tool-output-conventions)
- Milestones: M1 (`list_courses`), M2 (`get_course`, previous seasons)
