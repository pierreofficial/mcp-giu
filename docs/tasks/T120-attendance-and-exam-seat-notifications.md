---
id: T120
title: Attendance-warning and exam-seat notifications
status: In Review
milestone: M14
related_prds: [P13, P11]
related_decisions: [D18, D16]
depends_on: [T117]
pr: "https://github.com/pierreofficial/mcp-giu/pull/297"
issue: 276
---

# T120: Attendance-warning and exam-seat notifications

**Related:** [P13](../prd/P13-telegram-notifications.md), [P11](../prd/P11-student-portal.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D16](../tdr/D16-portal-access.md)  
**Engineering:** [cms-reference: attendance warnings](../engineering/cms-reference.md#student-portal-attendance-warnings), [cms-reference: exam seats](../engineering/cms-reference.md#student-portal-exam-seats-viewexamseat_maspx)  
**Depends on:** [T117](T117-notifier-service-and-scheduler.md)

## What

Hourly checks of the attendance-warnings and exam-seats pages send a message for a new warning, a higher level, or published or changed seats ([P13](../prd/P13-telegram-notifications.md) R11, R12).

## Why

Both are time-critical and easy to miss.

## How

1. Reuse the [T091](T091-get-attendance-warnings.md) and [T092](T092-get-exam-seats.md) parsers.
2. Fingerprint per course (warning level) and per exam (course, date, hall, seat); compare as in [T117](T117-notifier-service-and-scheduler.md).
3. Seats every 15 minutes after the first new seat is found for any student, back to hourly after 3 quiet days ([T117](T117-notifier-service-and-scheduler.md) Q1).
4. A closed page (system message) is skipped without a message.
5. Messages include the warning level, and each new or changed exam's course, date, start time, hall and seat, one line per exam (Q1, P13 R11 and R12).

## Acceptance criteria

- [x] A new warning, a higher level, new seats and a changed seat each send one message (tests): `tests/integration/test_notifier_attendance_and_seats.py` (`test_a_new_warning_or_a_higher_level_sends_one_message`, `test_warnings_that_go_away_send_nothing`, `test_new_seats_go_as_one_message_and_bring_the_faster_cadence`, `test_a_changed_seat_is_marked_changed`), `tests/unit/test_notifier_attendance_and_seat_messages.py`.
- [x] A closed page sends nothing (test): `tests/integration/test_notifier_attendance_and_seats.py` (`test_a_closed_page_sends_nothing`).

### How it was built

- [`notify/attendance_and_seats.py`](../../src/giu_cms_mcp/notify/attendance_and_seats.py) has the two checks, registered in `registered_checks()` ([`notify/service.py`](../../src/giu_cms_mcp/notify/service.py)). Each reads one portal page with a GET through the [T091](T091-get-attendance-warnings.md) and [T092](T092-get-exam-seats.md) parsers; the [T117](T117-notifier-service-and-scheduler.md) framework does the baseline, the comparison, the dedup and the sending.
- **Attendance warnings:** one item per course and level, keyed by the season label, the course code and the level, with an empty fingerprint.
  - A new warning or a higher level is a new key: one message with the level. Level 3 says the course is dropped.
  - A level that goes back down finds its key stored and sends nothing; a warning that goes away sends nothing.
  - Known edge: a warning first seen at level 2 and then corrected to 1 sends a level-1 message, since level 1 was never seen.
- **Exam seats:** one item per exam, keyed by the "Course Name - Season" cell and the exam type (a counter tells apart two exams of the same course and type), fingerprinted by the date, start time, hall and seat.
  - A published exam is a new key, a moved one a changed fingerprint. All of one check's new and changed exams go as **one** message, one line per exam (course, exam type, date, start time, hall, seat), changed ones ending in "(changed)". Lines that don't fit 1,000 characters end in "…and N more".
  - An exam taken off the page sends nothing.
- Framework additions in [`notify/checks.py`](../../src/giu_cms_mcp/notify/checks.py), small and optional: `News.changed` (the key was stored with another fingerprint), and `grouping_for(check)`: a check with a `group(news)` method builds its own messages (the seats' one message); others keep `group_messages` (one by one, or a summary above five).
- Templates `attendance_warning`, `attendance_dropped` and `exam_seat` in [`notify/messages.py`](../../src/giu_cms_mcp/notify/messages.py); no slot can carry a grade.
- The 15-minute seat cadence after a first new seat, and back after 3 quiet days, is the round's (`Cadence(fast=…)` in [`notify/settings.py`](../../src/giu_cms_mcp/notify/settings.py)); the test above checks it with the real check.
- A closed page redirects to the system message; the portal client raises `PortalServiceClosed`, and the round records `closed` without a message.
- No migration.

## Blockers

None. [T117](T117-notifier-service-and-scheduler.md) is merged.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Include the warning level in the message (proposed yes), and the hall, seat and time (proposed no) | Answered | Owner, 2026-12-22: both. The level, and the exam's date, time, hall and seat ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22)). |
