---
id: T143
title: Wait for the rate limit instead of refusing
status: Done
milestone: M8
related_prds: [P05, P11]
related_decisions: [D08, D16]
depends_on: [T010, T088, T137, T138]
pr: "https://github.com/pierreofficial/mcp-giu/pull/351"
issue: 350
---

# T143: Wait for the rate limit instead of refusing

**Related:** [P05](../prd/P05-search-and-sync.md), [P11](../prd/P11-student-portal.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D16](../tdr/D16-portal-access.md)  
**Engineering:** [operations: rate limits](../engineering/operations.md#rate-limits), [design system: errors](../engineering/design-system.md#errors), [CMS reference: politeness](../engineering/cms-reference.md#politeness)  
**Depends on:** [T010](T010-per-user-rate-limiter.md), [T088](T088-portal-client.md), [T137](T137-stateless-mcp.md), [T138](T138-log-refused-mcp-requests.md)

## What

A tool call that goes over the student's own limit (30 requests a minute, burst of 10) waits a few seconds for its turn instead of failing. This holds for every CMS and portal tool. The limit doesn't change.

## Why

One question such as "my attendance in all my courses" makes the AI app call a tool once per course, and each portal call costs several requests. The later calls were refused at once with `rate_limited`, although a few seconds would have been enough, and the text ("in the last minute") made the AI give up. The owner hit this himself on 2026-12-23 and asked for a general fix, not only for attendance.

## How

1. **Waiting** ([`cms/rate_limiter.py`](../../src/giu_cms_mcp/cms/rate_limiter.py)): each student has one queue for CMS and portal requests, served in arrival order. A request takes its place in the allowance only when its turn comes, so a wait that is given up uses up nothing.
2. **Budget:** `GiuServer` runs each tool call inside `waiting_allowed()`, which gives it 15 seconds of waiting in all, not per request. Requests of one call that wait side by side count once. A call that can't be served in time returns `rate_limited` right away instead of waiting for nothing.
3. **CMS requests** wait on the event loop. **Portal requests** wait in the client's worker thread, in a pool of the session pool's own (64 threads), so waiting students can't use up the threads everyone's database calls run in. One portal request of a student runs at a time; the others queue on the event loop.
4. **A client that leaves:** cancelling a task doesn't stop its thread, so each portal call has a stop signal that is checked while waiting and before every hop.
5. **After a wait** the student's session is looked up again: they may have disconnected or signed in again meanwhile.
6. **File downloads** take their allowance before the per-file lock and the database connection.
7. **Not waiting:** `sync` and `get_portal_service_status` turn a refusal into a partial result, so they keep the immediate refusal. So does a sync that continues after another tool's reply. The notifier and the sign-in call the clients directly and never used this limiter.
8. **Error text:** `rate_limited` says that it is GIU MCP's own short limit and not the university's, how many seconds to wait, and that the student should see what already arrived.
9. **Page reuse** ([`portal/client.py`](../../src/giu_cms_mcp/portal/client.py), in its own commit): on the course grade and attendance pages, several choices within a minute cost one GET instead of one each. The page is kept in the student's own client, every choice is posted from the GET's form, and an answer counts only if the portal marks the posted course as the chosen one. Otherwise the client reads the page again and stops reusing it. The rules are in the [CMS reference](../engineering/cms-reference.md#student-portal-read-only-postbacks). The transcript (its unlocked page was never seen) and the previous semester (a chained dropdown) read the page each time, and so does the notifier.

## Acceptance criteria

Tests are in `tests/unit/test_rate_limit_waiting.py` unless another file is named.

- [x] The limit values and the server-wide caps are unchanged, and waiting never sends more than 30 requests in a minute: `test_waiting_never_lets_more_than_30_out_in_a_minute`.
- [x] Requests over the limit wait in arrival order, CMS and portal in one queue: `test_waiting_requests_go_in_the_order_they_arrived`, `test_a_cms_and_portal_burst_shares_the_allowance`.
- [x] The wait is at most about 15 seconds per tool call, then `rate_limited`: `test_side_by_side_waits_of_one_call_count_once_and_other_calls_have_their_own`, `test_a_request_that_cannot_make_it_in_time_is_refused_without_waiting`, `test_calls_that_cannot_fit_say_so_without_sending_a_part`.
- [x] A waiting call stops when its client leaves, and uses up nothing more: `test_a_student_who_leaves_while_a_cms_request_waits_sends_nothing`, `test_a_student_who_leaves_while_a_portal_request_waits_stops_the_thread`, `test_a_student_who_leaves_while_queued_behind_a_portal_request`, and through the real app `tests/unit/test_web.py::test_a_client_that_leaves_while_its_call_waits_ends_it_as_cancelled`.
- [x] Waiting blocks neither the event loop nor another student: `test_one_student_waiting_does_not_slow_another`, `test_a_waiting_portal_request_does_not_slow_another_student`.
- [x] A waiting download holds no database connection: `tests/integration/test_file_download.py::test_several_files_at_once_wait_without_holding_a_connection`.
- [x] `sync` and `get_portal_service_status` still refuse at once: `test_every_tool_waits_except_those_that_give_a_partial_result`, `tests/integration/test_sync_tool.py`. `sync` leaves waiting requests to the student: `test_waiting_requests_are_not_available_to_sync`.
- [x] The error says whose limit it is, how long to wait and what to do meanwhile: `tests/unit/test_tool_output.py::test_the_rate_limit_error_says_whose_limit_and_how_long`.
- [x] Attendance for 6 courses and grades for 6 courses, asked for at once, all succeed: `test_six_courses_at_once_all_answer_within_the_limit`.
- [x] A reused page never shows another course or another student's data, and falls back to a fresh GET (all in `tests/unit/test_portal_page_reuse.py`): `test_several_choices_cost_one_get_and_each_shows_its_own_course`, `test_two_students_never_share_a_page`, `test_an_answer_that_does_not_show_the_choice_is_not_used`, `test_a_portal_that_refuses_the_older_page_is_asked_again_with_a_fresh_one`.
- [x] The real portal accepts several choices from one GET (Q1). Live check by the coordinator on 2026-12-23 with this branch's code (`656634e`), read-only, one account: on the course grades page and on the attendance page, 4 of the 6 courses each were read by reusing one page. Every reused answer marked the posted course as chosen, 3 of 3 per page were identical to a fresh read, no answer matched another course's, and `portal_page_reuse_refused` never appeared. 25 requests in total.

## Notes

- **Measured** through a real MCP client against the fake portal, with a new portal session and the 6 calls sent at once. Requests exclude the NTLM legs:

  | Case | Before | Waiting only | Waiting and page reuse |
  |---|---|---|---|
  | Attendance, 6 courses | 10 requests, 3 of 6 calls answered, 1.1 s | 15 requests, 6 of 6, 10.0 s | 10 requests, 6 of 6, 1.1 s |
  | Grades, 6 courses | 10 requests, 3 of 6 calls answered, 1.1 s | 15 requests, 6 of 6, 10.0 s | 10 requests, 6 of 6, 1.0 s |
  | Both at once, 12 calls | 10 requests, 3 of 12 calls answered, 1.2 s | 17 requests, 7 of 12, 14.0 s | 17 requests, 12 of 12, 14.0 s |

- **If the real portal refuses an older page**, the first reuse costs one more request, and then the numbers are those of waiting only.
- **A very large request can still be refused.** The limit itself doesn't grow, so a call that would need more than about 15 seconds of waiting returns `rate_limited`, with the seconds to wait.
- **`duration_ms` of `tool_call` includes the wait.** No alert or dashboard uses it today.
- **Rollback:** revert the PR and deploy. There is no data or setting to undo. Page reuse alone: revert its commit.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does the real portal accept several course choices posted from one GET, and does each answer mark the right course as chosen? If not, the page reuse commit is reverted and the waiting stays. | Answered | Coordinator, 2026-12-23: yes, for both pages, checked live (acceptance criteria). Limits of the check: one account, 4 of 6 courses. |
| Q2 | [D16](../tdr/D16-portal-access.md) said a choice is posted from the page "just read". Is a page read at most a minute earlier in the same session fine? | Answered | Coordinator, 2026-12-23: yes. The plan the owner approved that day had short-lived page reuse, on condition that the live check passed (Q1). |
