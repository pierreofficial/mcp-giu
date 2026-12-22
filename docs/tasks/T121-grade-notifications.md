---
id: T121
title: Grade notifications: midterms, transcript, course grades
status: Blocked
milestone: M14
related_prds: [P13, P11]
related_decisions: [D18, D16]
depends_on: [T117]
pr: ""
issue: 277
---

# T121: Grade notifications: midterms, transcript, course grades

**Related:** [P13](../prd/P13-telegram-notifications.md), [P11](../prd/P11-student-portal.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D16](../tdr/D16-portal-access.md)  
**Engineering:** [cms-reference: midterm results](../engineering/cms-reference.md#student-portal-midterm-results-checkgrade_maspx), [cms-reference: course grades](../engineering/cms-reference.md#student-portal-course-grades-checkgrade_maspx-postback), [cms-reference: transcript](../engineering/cms-reference.md#student-portal-transcript-transcript_maspx)  
**Depends on:** [T117](T117-notifier-service-and-scheduler.md)

## What

For students with grade access, the notifier says a midterm result is out (hourly), the transcript changed or is locked (daily; every 2 hours after the first change is found for any student, until 3 quiet days pass), or a course has a new or changed grade (every 6 hours). **The grade itself is never sent** ([P13](../prd/P13-telegram-notifications.md) R13–R16).

## Why

Grades are the most-asked portal question; the owner wants only "it's out" in Telegram (2026-12-22).

## How

1. Reuse the [T093](T093-get-midterm-results.md), [T099](T099-get-transcript.md) and [T097](T097-get-course-grades.md) parsers and their read-only postbacks; no new request type.
2. Fingerprint per course and element with the keyed-hash helper of [T113](T113-notifications-data-model.md) (purpose, user, category), and store nothing else. Never log or store a value.
3. Course grades: one round reads every current course in one portal session; slowed to 12 hours past about 1,800 students (P13 capacity).
4. Transcript locked by evaluations: one message per lock, saying how many evaluations are pending.
5. Skip the category when grade access is off, and turn it off when grade access is turned off.
6. The transcript's results layout has not been seen live ([T099](T099-get-transcript.md)): fingerprint the whole result table, so any change counts, until the layout is confirmed.
7. A distinctive-values test ([F7](../engineering/security-review-T111.md#f7-low-planned-no-end-to-end-test-that-grade-values-stay-out)): grade fixtures with unusual values (for example 17.25, 93% and a GPA of 1.37) run through every grade check, the summary message and the re-arm summary; neither the sent texts nor any log line contain them.
8. Element names that look like a value (matching `\d+(\.\d+)?\s*(/|%)`) are cut from messages.

## Acceptance criteria

- [ ] A new midterm, a changed transcript and a new course grade each send one message with no value (tests).
- [ ] The message-content test finds no number from the grade fixtures in any message.
- [ ] No grade category runs without grade access (test).
- [ ] The distinctive-values test passes for every grade category, the summary and the re-arm summary, in messages and logs.
- [ ] Two students with the same grade get different fingerprints (test).

## Blockers

Waits for [T117](T117-notifier-service-and-scheduler.md).

## Open questions

None.
