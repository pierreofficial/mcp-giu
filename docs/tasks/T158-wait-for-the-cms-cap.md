---
id: T158
title: Wait for the CMS cap instead of failing
status: In Review
milestone: M7
related_prds: []
related_decisions: [D18]
depends_on: [T059, T116, T143]
pr: https://github.com/pierreofficial/mcp-giu/pull/389
issue: 385
---

# T158: Wait for the CMS cap instead of failing

**Related:** [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Depends on:** [T059](T059-global-cms-cap.md), [T116](T116-shared-rate-budget.md), [T143](T143-wait-instead-of-refusing.md)

## What

When many students use the server at once, a tool call waits for its turn at the CMS instead of failing with "try again". One call waits until 40 seconds after it started at most.

## Why

The whole server sends at most 5 requests a second to the CMS. A request that would have waited more than 2 seconds for its slot was refused. In a crowd most students got an error, tried again, and made the crowd bigger: of 40 students opening a new file at the same moment, about half were refused.

## How

1. A tool call already carries a `WaitBudget` for the per-user limit. It now also has a deadline for the CMS cap, 40 seconds after the call started (`CALL_MAX_CAP_WAIT_SECONDS`). It is one limit for the whole call, however many pages the call reads.
2. A request whose slot comes after the deadline is refused at once with the same `rate_limited` error as before. It doesn't wait first. Every request may still wait 2 seconds, as before, so a call past its deadline can use a free slot.
3. Nothing changes for portal requests, `sync`, `get_portal_service_status`, the notifier and everything else outside a tool call. The rate stays 5 a second.
4. After a wait, the request asks for the student's session again, so a student who disconnected meanwhile sends nothing.
5. The 120-second limit of a file download starts when the CMS answers, so waiting for a turn doesn't count as download time.
6. Two tests of the shared cap measured real time and failed on busy CI machines. They now check the slots the database gave out.

## What to know

- **What a waiting call holds:** no thread and no database connection. A first download holds the lock of its own file, so only students who want that same file wait with it.
- **A call the app gives up on:** when an app closes the connection, the call stops. If it was waiting for its turn, that slot stays unused, which costs the others a fifth of a second. Giving the slot to the next request was built, measured and left out, to keep the code simple: it only matters when apps give up early in a big crowd (numbers below).
- **One student with many calls:** the per-user limit comes first, so one student gets at most 30 of the 300 slots in a minute. With one student sending 40 calls side by side again and again, the other 29 had the same times as before.
- **Replies in parts:** `overview`, `get_announcements` without a course and `link_notifications` show the error in place of each part they couldn't read, and fail only when they could read nothing. That is unchanged.
- **The notifier** takes only slots that are free now, so it sends nothing while students wait in line. That was already so whenever the cap was full.

## Acceptance criteria

- [x] A tool call waits for the cap up to one limit for the whole call, and then gets the existing error. Evidence: `tests/unit/test_rate_limit_waiting.py::test_a_tool_call_waits_for_the_cms_cap_until_its_limit`, `test_the_cap_limit_counts_from_the_start_of_the_call`.
- [x] Everything else still waits 2 seconds at most. Evidence: the same tests and the unchanged tests of T059, T116 and T143.
- [x] A student who disconnects during the wait sends nothing. Evidence: `test_a_student_disconnected_during_the_cap_wait_sends_nothing`.
- [x] Waiting doesn't use up the time of a download. Evidence: `tests/unit/test_download_original.py::test_waiting_for_a_turn_at_the_cms_is_not_download_time`.
- [x] The two flaky tests pass on a slow machine and still fail when the cap is broken. Evidence: with a random delay of up to 0.5 s in every transaction, both passed 3 of 3. `test_processes_share_one_cap` failed 3 of 3 without the row lock, and `test_background_requests_keep_to_their_own_cap` failed with twice the background rate.
- [x] Measured before and after. Evidence: below.

## Measurement

The production image with 0.5 CPU and 1 GiB, a real Postgres and a made-up CMS that answers in 0.3 s and logs in in 2.3 s. Measured on a PC with Docker Desktop while other tests ran on it. A student whose call fails tries again 5 seconds later, at most 6 times.

40 students open a new file each, all at once, three rounds:

| | Before | After |
|---|---|---|
| Refused | 20, 24, 21 | 0, 0, 0 |
| Slowest answer | 7.1-7.3 s | 12.1-13.4 s |

50 students arrive within a minute, two rounds. The cap is rarely full, so nothing changes:

| | Before | After |
|---|---|---|
| Refused | 0 | 0 |
| Total wait per student, median | 5.2-5.5 s | 5.1-5.2 s |
| Total wait per student, p95 | 12.0-13.0 s | 12.3-13.7 s |
| Longest call | 9.7-10.0 s | 10.0 s |

200 students arrive within a minute, two rounds:

| | Before | After, 40 s | 120 s instead |
|---|---|---|---|
| Students who got everything | 134, 119 | 200, 200 | 200, 200 |
| Refused CMS requests | 1,121, 1,286 | 748, 743 | 57, 81 |
| Calls that failed or came back in part | 971, 1,100 | 250, 245 | 28, 37 |
| Total wait per student, median | 118, 103 s | 104, 109 s | 91, 91 s |
| Total wait per student, p95 | 170, 151 s | 172, 175 s | 171, 167 s |
| Longest call | 125, 93 s | 86, 88 s | 145, 128 s |

The "before" times include students who gave up, so they look better than they were.

40 seconds instead of 120 costs about 15 seconds of median total wait and more calls that students must repeat, almost all `overview` and `get_course`. In return no call takes over two minutes, which apps may not wait for: only Claude documents its limit.

**If apps gave up after 30 seconds** (a guess, no app documents that), 200 students in a minute would do worse. One run each, so the difference is only a rough guide:

| | This change | Unused slots given to the next request |
|---|---|---|
| Students who got everything | 178 | 194 |
| Calls the app gave up on | 396 of 1,172 | 338 of 1,134 |
| Slots left unused | 87 | 17 |
| Total wait per student, median | 142 s | 128 s |
| Total wait per student, p95 | 221 s | 213 s |

With 50 students the longest call took 10 seconds, so no app would give up.

**How much longer than 40 seconds a call can take.** In the table above the slowest `overview` took 88 s, of which 36 s were the wait for the cap. Most of the rest was the web process using its whole half CPU. That came from Docker Desktop, where passing work between threads costs much more. On GitHub's Azure machines, with the same limits and [T159](https://github.com/pierreofficial/mcp-giu/pull/384) added, the longest call took 40.1 to 40.3 s and the median total wait was 44.5 s, so there the cap is the limit and not the CPU ([T162](T162-web-on-one-core.md)). The other numbers in this section were not measured again there.

## Blockers

None.

## Open questions

- At a deploy, Container Apps gives a stopping process 30 seconds, so a call that has just started to wait can be cut off. The app shows a connection error and the student asks again. Setting `terminationGracePeriodSeconds` to 60 would avoid it.
