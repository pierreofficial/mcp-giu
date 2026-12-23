---
id: T121
title: Grade notifications: midterms, transcript, course grades
status: In Review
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

> **Amended 2026-12-23 (owner decision, [T136](T136-grade-values-in-telegram.md)):** this stays the default, and those messages now end with "💡 Send /grades on to see your grades right here." A student who sends `/grades on` gets the midterm and course grade values in the message, as spoilers. The transcript is unchanged. Values are still never stored or logged.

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

- [x] A new midterm, a changed transcript and a new course grade each send one message with no value (tests): `tests/integration/test_notifier_grade_rounds.py` (`test_a_new_midterm_is_one_message_without_its_value`, `test_a_transcript_change_is_one_message`, `test_a_new_course_grade_is_one_message_all_courses_in_one_session`, `test_a_locked_transcript_is_one_message_per_lock`).
- [x] The message-content test finds no number from the grade fixtures in any message: `test_distinctive_values_reach_no_message_and_no_log` (since T136 `test_distinctive_values_reach_no_log_and_only_an_opted_in_message`, with `/grades` off and on); the template check of [T117](T117-notifier-service-and-scheduler.md) (`test_a_template_slot_that_could_carry_a_grade_is_refused`) refuses a value slot, and the new templates have none.
- [x] No grade category runs without grade access (test): `test_no_grade_category_runs_without_grade_access`.
- [x] The distinctive-values test passes for every grade category and the summary, in messages and logs: `test_distinctive_values_reach_no_message_and_no_log`, now `test_distinctive_values_reach_no_log_and_only_an_opted_in_message` (17.25, 93% and a GPA of 1.37 through the midterm, transcript, lock and course-grade checks, a 6-item summary and a failing check's log line; every log record's message and extra fields). **The re-arm summary** is covered since [T123](T123-password-expiry-estimate.md): the test turns notifications back on and checks "✅ Notifications are back on." and the catch-up summary of all three grade categories too.
- [x] Two students with the same grade get different fingerprints (test): `test_two_students_with_the_same_grade_store_different_fingerprints`.

### How it was built

- [`notify/grade_checks.py`](../../src/giu_cms_mcp/notify/grade_checks.py) has the three checks; `registered_checks()` in [`notify/service.py`](../../src/giu_cms_mcp/notify/service.py) adds them. They use the [T093](T093-get-midterm-results.md), [T097](T097-get-course-grades.md) and [T099](T099-get-transcript.md) parsers and postbacks on the notifier's portal client; the notifier allow-list is unchanged.
  - **Midterms** (`midterms`, hourly): one GET of `CheckGrade_m.aspx`. A course whose percentage appears or changes: "📝 {course}: midterm grade is out".
  - **Course grades** (`course_grades`, every 6 hours): every course on the list in one portal session. "📝 {course}: new grade: {element}" for a row whose grade appears or changes; a row without a grade yet is not news. Above 5 new items the framework's summary is sent instead. **Cost:** a GET and a postback per course (2N requests for N courses), not P13's "1 GET + 6 postbacks", because each course's postback needs a fresh page.
  - **Transcript** (`transcript`, daily; the fast cadence of T117 applies): the latest study year. The fingerprint covers the year and the whole result table (every row and the GPA lines) until the layout is confirmed live (step 6): "🎓 Your transcript was updated."
  - **Lock** (step 4): when the study-year list is locked, the count comes from the names after the last ":" in `ContentPlaceHolder1_msgLbl` (joined by "." with no space, as seen live and in the fake portal; "Dr. Name" keeps its dot). "🔒 Your transcript is locked until you finish 2 evaluations", or "your pending evaluations" when no name can be read. One message per lock: the lock item's fingerprint stays "locked" while it lasts, so evaluations done meanwhile send nothing. Its sent-log event is the latest year and the names, so a lock in a new year, or for other staff, is a new lock. **Limit:** the sent log keeps events for 90 days, so a second lock for the same year and the same staff within 90 days is not sent again. The unlock is silent: a new `Item.silent` flag in [`notify/checks.py`](../../src/giu_cms_mcp/notify/checks.py) saves a fingerprint without sending.
- **No values** (R16, steps 2 and 8): the fingerprints are the HMACs of T117 (keyed by purpose, user and category), so nothing else is stored. Course and element names go through `without_values`, which cuts `\d+(\.\d+)?\s*(/|%)` and also a bare "N/" and any decimal ("Quiz 3 (17.25/20)" becomes "Quiz 3"); an element that is only a value falls back to its kind ("Quiz"), then to "📝 {course}: a new grade is out". A course label is shortened to the part before " - ". A failing check logs only its category and the error type (T117).
- **Grade access** (step 5): before the round logs in, `notify/round.py` checks `users.grade_access_at`. Without it, `drop_grade_categories` removes the grade categories from the settings and the schedule, and they don't run.
- **Capacity** (step 3): an hourly job in the service counts the students with `course_grades` scheduled. Above `COURSE_GRADES_SLOW_AFTER` (1,800) the cadence becomes 12 hours, and it goes back below that.
- `RunResult.LOCKED` is not recorded: a locked transcript is a normal result with its own message.
- Tests: `tests/integration/test_notifier_grade_rounds.py` and `tests/unit/test_notifier_grade_checks.py`. In `tests/integration/test_notifier_rounds.py`, `add_student` now gives grade access unless `grade_access=False`.
- No migration.

## Blockers

None. [T117](T117-notifier-service-and-scheduler.md) is merged.

## Open questions

None.