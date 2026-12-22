---
id: T120
title: Attendance-warning and exam-seat notifications
status: Blocked
milestone: M14
related_prds: [P13, P11]
related_decisions: [D18, D16]
depends_on: [T117]
pr: ""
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

- [ ] A new warning, a higher level, new seats and a changed seat each send one message (tests).
- [ ] A closed page sends nothing (test).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Include the warning level in the message (proposed yes), and the hall, seat and time (proposed no) | Answered | Owner, 2026-12-22: both. The level, and the exam's date, time, hall and seat ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22)). |
