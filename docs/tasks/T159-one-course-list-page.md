---
id: T159
title: Read one course list page instead of two
status: In Review
milestone: M7
related_prds: [P02]
related_decisions: [D01]
depends_on: [T012, T016]
pr: "https://github.com/pierreofficial/mcp-giu/pull/384"
issue: 383
---

# T159: Read one course list page instead of two

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: all courses](../engineering/cms-reference.md#all-courses-viewallcoursestnaspx)  
**Depends on:** [T012](T012-list-courses-current.md), [T016](T016-all-courses-previous-seasons.md)

## What

`list_courses` for the current season reads the all-courses page, which the other course tools read anyway. A new conversation needs one CMS request fewer.

## Why

A new conversation usually starts with `list_courses`, which read the CMS home page, and goes on with `get_course`, `outline` or `read_file`, which read the all-courses page. All students together share 5 CMS requests a second, so in a crowd every saved request shortens the wait for everyone.

T012 used the home page because the all-courses page wasn't read yet. T016 kept it, although it found that the all-courses page marks the current season.

## How

`read_current_courses` in `tools/courses.py` returns the courses of the season marked as current. It reads the home page only when no season is marked. `overview` doesn't use this function and still reads the home page for unseen content.

## What reads differently

The courses, their order, the Active values and the wording come from the same formatter and the same table format. These things can differ:

- **Errors** name the other page: "The CMS page with all your courses was not found." instead of "The CMS home page with the course list was not found."
- **The "Cached ... ago" line** can appear on the first `list_courses` of a conversation, when another tool read the page earlier.
- **A student with no season marked as current**, for example one without any courses, needs two requests instead of one.

## Acceptance criteria

- [x] `list_courses` for the current season reads the all-courses page, and the home page only when no season is marked current. Evidence: `tests/unit/test_courses_tool.py::test_lists_the_current_courses`, `test_both_pages_give_the_same_current_courses`.
- [x] `overview` still reads the home page for unseen content. Evidence: `tests/unit/test_overview_tool.py`, unchanged.
- [x] The reply is the same as before on the fixtures, except for the differences above. Evidence: `test_both_pages_give_the_same_current_courses` compares the reply from each page for the same courses. The two "normal" fixtures themselves differ: the home page one has a third course.
- [x] One request fewer. Evidence: `list_courses` and then `get_course` with an empty cache sent 3 page requests before and 2 after, on the fake CMS. In the load test behind this task, 200 new students sent 787 requests instead of 987.
- [ ] On a real account, `list_courses` with `current` and with `all` show the same current courses in the same order. To be checked by the owner before the merge, see below.

## Blockers

None.

## Open questions

**Do both pages list the same current courses on a real account?** Checked live so far: the marked season is the home page's season (T016), and both pages had 6 current courses (T012, T017). Not checked: that they are the same 6 in the same order, and what the home page shows for a dropped course.

To check it before the merge, ask for `list_courses` with `season: "current"` and `refresh: true`, then with `season: "all"` and `refresh: true`, on the version without this change. The table of the first reply and the table under the season marked "current" in the second must have the same rows in the same order, including the Active column.
