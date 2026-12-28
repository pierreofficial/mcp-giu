---
id: T170
title: Grade weights and a grades skill
status: In Review
milestone: M10
related_prds: [P10, P11]
related_decisions: [D06, D19]
depends_on: [T151, T163]
pr: "https://github.com/pierreofficial/mcp-giu/pull/409"
issue: 408
---

# T170: Grade weights and a grades skill

**Related:** [P10](../prd/P10-file-reading-quality.md) (R17), [P11](../prd/P11-student-portal.md) (user story 9), [D19](../tdr/D19-course-context-from-file-text.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [design system: grade weights](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T151](T151-skills-and-search.md), [T163](T163-load-course-on-open.md)

## What

When a student asks "if I get full marks in the final, what do I get?" or "what do I need in the final to get 80%?", the AI gets the course's real grade weights from its files, with file and page, and rules for calculating with the student's own grades. It never guesses a weight, a grade or a university rule.

## Why

Without the weights the AI assumes some, or uses the rules of another university. The owner approved the design on 2026-12-28. A read-only check on production found the weights in the stored files of 13 of 14 current courses ([D19](../tdr/D19-course-context-from-file-text.md)).

## How

1. **The pages** (`store/grade_weights.py`): among the first 30 pages of the course's files, those that name a midterm and a final and have at least 3 percentages. The file access rule is part of the query.
2. **The files** are the links on the student's course page now. `file_access` can't say this: it keeps one row per student and file, so a file linked from two courses has only the course page seen last.
3. **The reply** (`tools/grade_weights.py`): `outline(course, task="grades")` gives the rules, the pages as they are written and the next calls, instead of the file list. Weights found, no weights, and files not read yet are three different replies.
4. **The skill** `grades` in `skills.py`. It goes without the shared rules, which are about reading lectures and allow general knowledge.
5. **The grade tools** end with a line that gives the `outline` call.
6. Opening the course this way loads the likeliest files first (introduction, outline, grading).

## Acceptance criteria

- [x] The page is found for each way real courses write their weights: lines, a table, OCR text, "best 2 of 3", "Tentative", each spelling of midterm, with and without a total, on page 25. Evidence: `test_a_page_with_the_weights_is_found`, `test_ocr_text_slides_and_zip_files_are_named`.
- [x] Unrelated pages with percentages aren't picked. Evidence: `test_another_page_is_not_picked`, `test_only_the_first_30_pages_of_readable_asked_files_count`.
- [x] The three states never look alike. Evidence: `test_the_reply_has_the_page_its_source_and_the_next_calls`, `test_all_files_read_without_weights_says_so`, `test_a_file_not_read_yet_is_never_no_weights`, `test_found_weights_still_name_the_files_not_read`, `test_grade_weights_in_a_new_course_are_not_known_until_its_files_are_read`, `test_with_loading_off_the_grades_task_says_how_to_get_the_files`.
- [x] A student gets no page of another student's course. Evidence: `test_grade_weights_come_only_from_files_the_caller_may_read`.
- [x] A file that left the course page isn't used; one linked from another course is. Evidence: `test_a_file_no_longer_on_the_course_page_is_not_used`, `test_a_file_from_another_course_on_this_page_counts`.
- [x] Pages that disagree are all shown with their sources. Evidence: `test_pages_that_disagree_are_all_shown_newest_file_first`.
- [x] The other tasks' replies didn't change, and the skill keeps the 300-token limit. Evidence: `test_outline_tool.py`, `test_skills.py`.
- [x] The sizes are measured, and the rules were tried with a model. Evidence: [Results](#results).

## Results

Sizes in tokens (characters / 4), with invented courses:

| Reply | Tokens |
|---|---|
| Weights found, one short page | 413 |
| Weights found, two pages (the second has 1,129 characters) | 740 |
| Files read, no weights found | 429 |
| Not known yet, 1 unread file | 457 |
| Not known yet, 13 unread files | 532 |
| Largest possible: 5 pages cut at 2,000 characters | 3,221 |
| `outline` description, before and after | 436 and 464 |
| `outline` parameters, before and after | 168 and 170 |
| Extra line in a `get_midterm_results` reply | about 24 |
| Extra line in a `get_course_grades` reply | about 28 |

Each `grades` reply includes 285 tokens of rules. The rules and replies of the other five tasks, and the descriptions of the grade tools, did not change.

**Query time**, on a local Postgres 18, for a course of 60 files with 30 pages each: p50 35 ms and at most 38 ms in a database of 3,260 files (97,800 pages), where Postgres reads only the course's files through the index. In a very small database (260 files) it scans the whole page table instead: p50 95 ms. The rule was tried on production before this task: p50 5 ms, p99 65 ms.

**Rules tried with a model (2026-12-28).** Six invented questions, each with complete tool results, were answered by fresh agents with a small model. This checks the wording only: it doesn't show how the ChatGPT, Claude or Gemini apps behave, or whether they call the tool.

| Case | First wording | Final wording |
|---|---|---|
| Mark needed for 80%, "best 2 of 3", tentative | 1 of 1 right | 1 of 1 |
| A file not read yet | 0 of 1: didn't say to ask again | 2 of 2 |
| Two pages that disagree | 0 of 3 (two of them after a change to the rule only): used the newest and didn't mention the other | 2 of 2 |
| Pass mark, letter grade and GPA | 1 of 1: said it has no GIU rules | 1 of 1 |
| No weights in the files | 1 of 1: asked the student | 1 of 1 |
| Midterm not out, newer announcement | 0 of 1: no range | 2 of 2: 66.5% to 96.5% |

The case of two pages needed a change in the reply, not only in the rules: the words "newest first" made the model pick the first page.

## Blockers

None.

## Open questions

- **Q1. What is the portal's midterm percentage a percentage of?** The skill says: of the midterm itself. The repository only calls it "midterm percentage", and this wasn't checked on the real portal.
- **Q2. Weights drawn as a chart, or written as 0.2.** Not supported: plot axes show the same numbers, and wrong pages can only be counted on real courses ([D19](../tdr/D19-course-context-from-file-text.md#open-points)).
