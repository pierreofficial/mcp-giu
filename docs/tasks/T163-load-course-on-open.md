---
id: T163
title: Load the whole course when a student opens it
status: In Review
milestone: M10
related_prds: [P05, P10]
related_decisions: [D06, D09, D10, D14]
depends_on: [T149, T151]
pr: "https://github.com/pierreofficial/mcp-giu/pull/397"
issue: 394
---

# T163: Load the whole course when a student opens it

**Related:** [P05](../prd/P05-search-and-sync.md) (R5, R7, R8, R10, R11), [P10](../prd/P10-file-reading-quality.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D10](../tdr/D10-on-demand-announcement-tracking.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits), [testing](../engineering/testing.md), [data-model](../engineering/data-model.md)  
**Depends on:** [T149](T149-fast-page-images.md), [T151](T151-skills-and-search.md)

## What

When a student opens a course, the server answers as fast as today and then, for a short bounded time, downloads the rest of that course's files with the student's CMS session that is already open. Search then covers the whole course within seconds, and never says something is "not there" while files of the course are unread.

## Why

Owner request (2026-12-27). In production only 105 of the 558 files linked in the 16 courses of 5 students are stored (about 19 %), and search can't find what was never read. The CMS is fast (11 files, 24.9 MB in 3 s); the wait is ours: 30 requests a minute per student, shared by pages and files. Classmates need the same files, and all of the course matters.

The owner approved two rule changes on 2026-12-27:

- **A.** Loading may run automatically for a short time after a reply (P05 R10).
- **B.** Up to 40 file downloads in a row per student. The server-wide cap of 5 CMS requests a second doesn't change, and there are no parallel logins or connections per student.

## How

1. **One loader** (`loading.py`), used by automatic loading and by a paused `sync`. It works from "files on the page now, minus files stored", never from a saved position, so a restart, a deploy or a page that changes meanwhile is harmless.
2. **After the reply:** `get_course`, `outline`, `search` with a `course`, `read_file` and `view_page` count as opening a course. One course at a time per student, the most recently opened first.
3. **The student goes first:** a background request starts only when the student has none running and a server-wide slot is free, and gives way to the student's next request.
4. **Downloads have their own allowance** next to the page-request allowance.
5. **Search with a `course`** reads the unread files closest to the question first, names the unread ones, and reads the page again before it says something isn't there. It uses only the files that are on the course page now.
6. **An off switch** in the style of the other switches (`mcp-giu kill-switch --loading on`).

The limits, their reasons and the worst case toward the CMS are in [operations: course loading](../engineering/operations.md#course-loading).

## Acceptance criteria

- [x] Opening a course answers as fast as before, and its files are loaded after the reply, for a bounded time. Evidence: `test_the_reply_comes_before_any_file_and_the_rest_follows`, `test_loading_ends_after_its_time_and_the_next_call_goes_on`, `test_a_cached_reply_after_a_restart_doesnt_wait_for_the_login`; first reply 2.5 to 2.6 s before and after ([Results](#results)).
- [x] Nothing new is kept to do it: no password, vault key or longer session. Evidence: `test_loading_asks_for_no_credentials`, `test_loading_stops_when_the_session_ends_and_goes_on_with_the_next_call`, `test_a_student_without_a_session_gets_no_login`.
- [x] Up to 40 downloads in a row per student, within the unchanged server-wide cap, on one connection. Evidence: `test_loading_has_its_own_allowance_and_goes_on_when_it_refills`, `test_course_loading_takes_only_slots_students_dont_need`, `test_the_students_request_goes_before_the_next_download`.
- [x] The files closest to a question are read first. Evidence: `test_the_files_closest_to_the_question_are_read_first`.
- [x] Search says its results are incomplete and names the unread files while a course is loading. Evidence: `test_the_files_closest_to_the_question_are_read_first`, `test_a_search_names_files_with_ocr_left_and_doesnt_wait_for_them`.
- [x] A file is downloaded once for everybody, and nobody waits for another student's loading. Evidence: `test_classmates_share_the_work_and_nobody_gets_stuck`.
- [x] The off switch stops loading at once, without a deploy. Evidence: `test_the_off_switch_stops_a_running_loading`, `test_course_loading_has_its_own_switch`.
- [x] Each of the 11 edge cases has a test. Evidence: [Edge cases](#edge-cases).
- [x] Before and after are measured with a slow fake CMS, for one student and for 50. Evidence: [Results](#results).

## Edge cases

The tests are in `tests/integration/test_course_loading.py`, unless another file is named.

| # | Case | What happens | Tests |
|---|---|---|---|
| 1 | New file on the page | The reply comes from the cache; then the page is read again (at most every 2 minutes) and only what is missing is loaded. A search that finds nothing reads the page again first | `test_a_new_file_is_loaded_after_a_reply_from_the_cache`, `test_a_search_without_results_reads_the_page_again_first`, `test_a_search_says_so_when_the_page_cant_be_read_again` |
| 2 | File replaced | Search uses only the version that is on the page now | `test_search_uses_only_the_current_version_of_a_file` |
| 3 | File removed | It leaves search, stays readable with a note, and returns when it's back. An empty, failed or changed page never counts as "all removed" | `test_a_removed_file_leaves_search_and_stays_readable_with_a_note`, `test_a_faulty_page_never_means_every_file_was_removed` |
| 4 | File added while loading, or a restart | Nothing is skipped or loaded twice | `test_files_added_and_a_restart_while_loading_skip_and_repeat_nothing` |
| 5 | Download or extraction failed | A temporary failure is tried again after 5 minutes, 3 times in all; a permanent one isn't. The student gets the reason | `test_a_missing_file_is_tried_once_and_named_with_its_reason`, `test_a_failing_download_is_tried_again_later_a_limited_number_of_times`, `test_only_a_temporary_extraction_failure_is_tried_again` |
| 6 | A student waits for one file | Their request and their file go first | `test_a_file_a_student_waits_for_is_read_before_the_loaded_ones`, `test_the_students_request_goes_before_the_next_download`, `test_the_files_closest_to_the_question_are_read_first`, `test_a_search_names_files_with_ocr_left_and_doesnt_wait_for_them`, `test_ocr_queued_after_the_student_asked_goes_first_too`, `test_a_repeated_sync_doesnt_wait_for_the_loader` |
| 7 | Session ended, CMS down, switch, limit, restart | What is stored stays, the rest goes on with a later call, and no error reaches the reply | `test_loading_stops_when_the_session_ends_and_goes_on_with_the_next_call`, `test_a_cms_that_cant_be_reached_ends_loading_without_an_error`, `test_the_off_switch_stops_a_running_loading`, `test_loading_has_its_own_allowance_and_goes_on_when_it_refills`, `test_a_stopping_server_doesnt_wait_for_a_download`, `test_the_off_switch_stops_a_paused_sync`; `test_background_requests.py::test_stopping_a_stalled_download_doesnt_block_the_server` |
| 8 | Student leaves, or opens many courses | Loading ends 30 seconds after the last call; the course opened last goes first; `list_courses` loads nothing | `test_loading_ends_after_its_time_and_the_next_call_goes_on`, `test_the_course_opened_last_is_loaded_first`, `test_listing_the_courses_loads_nothing` |
| 9 | Large files | A file over 10 MB waits for the small ones; videos are never downloaded | `test_a_large_file_waits_for_the_small_ones_and_a_video_is_never_downloaded` |
| 10 | Two students, same course or file | One download, and nobody gets stuck | `test_classmates_share_the_work_and_nobody_gets_stuck` |
| 11 | 50 students at once | Students' own calls go first and searches don't wait; see [Results](#results) | `test_a_search_doesnt_wait_while_a_crowd_loads`; `test_background_requests.py`: `test_background_requests_never_take_the_slots_students_need`, `test_few_background_requests_run_at_once`; `test_shared_rate_budget.py::test_course_loading_takes_only_slots_students_dont_need` |

## Results

Measured with `tests/benchmark/course_loading.py`: a fake CMS with the speed of the real bursts (10 MB/s, 0.15 s a request, 2.3 s for the login), production's container limits (web 0.5 CPU and 1 GiB, worker 1 CPU and 2 GiB, 50 database connections) and every file unread at the start. "Before" is the T151 branch.

The runner numbers come from two runs after the last rebase on T151 (`ddaebe7`). A cell with two values or groups of values gives the first and the second run. The PC numbers are from before that rebase and were not repeated, because the runner's numbers for one student stayed the same.

### One student

26 files: on a GitHub runner 26 public PDFs, on a PC a real course of 24 MB. Before this task files are loaded only when the AI calls `sync` again and again, so "before" is the best case, with a new `sync` call right after each one.

| | Runner, before | Runner, after | PC, before | PC, after |
|---|---|---|---|---|
| First reply | 2.57, 2.55 s | 2.53, 2.59 s | 2.6 s | 2.64 s |
| All files downloaded | 62.8, 62.7 s | 16.8, 16.9 s | 62.7 s | 10.6 s |
| All text searchable | 63.2, 63.0 s | 17.7, 19.3 s | 63.0 s | 11.9 s |
| Text of pictures complete | 142, 144 s | 81, 91 s | 193 s | 116 s |
| Calls the AI makes for it | 466, 465 | 1, 1 | 510 | 1 |
| Answer from an unread file, question doesn't name it, p50 / max | 21.1 / 62.6, 21.1 / 62.6 s | 6.0 / 15.1, 6.7 / 11.4 s | 21.5 / 64.0 s | 8.8 / 10.4 s |
| Answer from an unread file, question names it, p50 / max | 21.1 / 62.6, 21.1 / 62.7 s | 1.6 / 5.9, 1.6 / 5.9 s | 21.6 / 64.3 s | 2.7 / 3.0 s |
| Right page in the first 1 / 3 / 10, one search after opening | 0 / 0 / 0 | 1.0 / 1.0 / 1.0 | 0 / 0 / 0 | 0.98 / 0.99 / 1.0 |
| The same with 19 % of the files stored, as in production | 0.23 / 0.23 / 0.23 | 1.0 / 1.0 / 1.0 | 0.24 / 0.24 / 0.24 | 0.99 / 1.0 / 1.0 |
| The same with every file read | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | 0.99 / 1.0 / 1.0 | 0.99 / 1.0 / 1.0 |

The student's own calls about a file that is read already, p50 / p95, second run on the runner:

| | Idle | While the course loads, before | While the course loads, after |
|---|---|---|---|
| `read_file` | 0.02 / 0.03 s | 0.02 / 0.03 s | 0.03 / 0.03 s |
| `view_page` | 0.01 / 0.04 s | 0.01 / 0.04 s | 0.04 / 0.04 s |
| `search` | 0.03 / 0.03 s | 0.04 / 0.75 s | 7.8 / 8.3 s on the runner, 0.08 / 0.12 s on the PC |

`search` is the one call that can take longer while a course loads: it waits up to 8 seconds when a file that matches the question by its name is still unread. This was so on the runner and not on the PC. The runner's loading was so short that "after" has only 2 rounds of calls.

### 50 students at once

50 students open 10 courses of 30 files within 2 seconds, on a GitHub runner. "Before" reads only the files the students ask for.

| | Before | After |
|---|---|---|
| First reply, p50 / p95 / max | 16.3 / 19.7 / 20.3, 16.4 / 19.6 / 20.3 s | 16.4 / 19.8 / 20.3, 16.5 / 19.9 / 20.4 s |
| Search, p50 / p95 / max | 0.02 / 0.04 / 0.3, 0.02 / 0.06 / 0.3 s | 0.03 / 8.2 / 8.4, 0.05 / 8.3 / 8.6 s |
| Answer from an unread file, p50 / p95 / max | 0.6 / 86 / 132, 0.6 / 91 / 136 s | 0.8 / 101 / 171, 0.9 / 112 / 172 s |
| Files read when the students left | 147, 147 of 300 | 300, 299 of 300 |
| Calls refused by the server-wide cap | 0, 0 | 0, 0 |
| Peak memory, web / worker | 246 / 867, 259 / 869 MiB | 248 / 879, 242 / 877 MiB |
| Database connections | 13, 14 | 15, 16 |
| Requests that reached the CMS | 347, 347 | 512, 513 |
| Most slots of the cap given in one second (second run) | 5 | 5 |

The first replies take 16 seconds before and after, because 50 logins in 2 seconds share a cap of 5 requests a second and a call now waits for its turn ([T158](T158-wait-for-the-cms-cap.md)). Before T158 they took 8 seconds, but half of the first calls were refused.

The slowest answers were slower with loading in both runs: the 95th percentile was 101 and 112 s, against 86 and 91 s. Half of the answers take less than a second in both versions. The runs before the rebase went both ways (102 and 137 s before, 74, 86 and 136 s after), so the size of this difference is not certain, but a crowd should expect no faster answers from loading in its first minutes. The gain comes afterwards: nearly every file is read, not half of them.

A search doesn't wait for unread files while more than 10 loadings run. In the first run of this measurement nearly every search waited its full 8 seconds. The 1 file left in the second run was not a failure: loading ended with the students' last calls and goes on with the next one.

On a PC that ran other benchmarks at the same time, the web process was at its CPU limit in both versions, and loading made calls slower: `search` took 4.6 s before and 11.5 s after (p50), and an answer 15 and 28 s. So the switch that stops loading ([operations](../engineering/operations.md#course-loading)) is also the first thing to try when the web process is short of CPU.

### Limits of the measurement

- The questions are the rarest words of sampled pages, so they are easier than a student's.
- When a search in the 50-student run has no answer, the benchmark reads the right file directly. A student doesn't know which file that is, so "before" looks better than it is.
- The slots of the cap were logged in the database. A login takes one slot and sends three requests, so in the second of a login more than 5 requests can reach the CMS. This was so before this task.
- The real CMS was not used.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | May the server load a course without being asked? | Closed | Yes, for a short time after a reply (owner, 2026-12-27) |
| Q2 | How many downloads in a row? | Closed | Up to 40 per student; the server-wide cap stays 5 requests a second (owner, 2026-12-27) |
| Q3 | What about new, replaced and removed files? | Closed | "Handle all the edge cases" (owner, 2026-12-27): the 11 [edge cases](#edge-cases) |