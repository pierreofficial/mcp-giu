---
id: P11
title: Student portal
status: Draft
last_updated: 2026-12-28
owner: pierreofficial
related_tdrs: [D16, D04, D08, D01, D19]
supersedes: null
superseded_by: null
---

# P11: Student portal

## Problem

Many of the questions students ask most are not answered by the CMS. Their timetable, attendance warnings, exam hall and seat, and midterm results are on the student portal (`portal.giu-uni.de`), a separate university site. Today a student must open the portal in a browser, log in and click through several pages, often on a phone, to answer "where is my exam tomorrow?" or "am I close to being dropped from a course?".

A read-only survey of the portal (2026-12-20, about 40 GET requests, no personal data kept) found that:

- the portal uses the **same NTLM login** as the CMS, so the server can reach it with the credentials it already holds ([D01](../tdr/D01-http-scraping-with-ntlm.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md));
- the schedule, attendance warnings, midterm results, exam seats, pending staff evaluations and the status of seasonal services are plain GET pages;
- per-course quiz and assignment grades, per-session attendance, the transcript and GPA, previous-semester grades and other groups' timetables are only shown after choosing from a dropdown, which the page sends as a POST "postback". The CMS rules forbid every postback ([D08](../tdr/D08-read-only-request-allow-list.md)), so these need a decision ([D16](../tdr/D16-portal-access.md));
- two reservation pages show the student's credentials for another GIU system in plain text, so the server must never open them.

## Users

All students. Most of all, students in exam periods (seats, halls, results) and students with attendance problems, often on a phone.

## User stories

1. As a student, I ask "What do I have tomorrow?" or "When is my next lab?" and get my own timetable for that day, with course, room, group and session type (lecture, lab or tutorial).
2. As a student, I ask "Do I have any attendance warnings?" and get each course with a warning and its level, with a plain note that level 3 means the course is dropped.
3. As a student, I ask "Where is my exam tomorrow?" and get the hall, seat, date and time for each exam. Outside exam periods I'm told there are no seats published yet.
4. As a student who turned on grade access, I ask "What did I get in the midterms?" and get my midterm percentage per course.
5. As a student, I ask "Why can't I see my transcript?" and I'm told which staff or course evaluations are still pending, because the portal locks the transcript until they are done.
6. As a student, I ask "Is the change-group request open?" or "Can I register for summer courses yet?" and get whether each seasonal service is open, and the portal's reason when it is closed.
7. As a student who turned on grade access, I ask "What are my quiz grades in CSEN 000?", "How many sessions did I miss in MATH 000?" or "What's my GPA?". These need postbacks and come in a later milestone, only if [D16](../tdr/D16-portal-access.md) allows them. Per-session attendance is not behind grade access ([T098](../tasks/T098-get-attendance-detail.md) Q1).
8. As a student who did not turn on grade access, no tool returns my grades, and the assistant tells me how to turn them on.
9. As a student who turned on grade access, I ask "What do I need in the final to get 80%?" and get the calculation from my own grades and the course's real weights, with the file and page they come from. The weights come from the course files ([P10](P10-file-reading-quality.md) R17), and the grade tools say how to get them ([T170](../tasks/T170-grade-context.md)).

## Requirements

| # | Requirement |
|---|---|
| R1 | The server reads the portal as the student with the credentials already in the vault. There is no second login and no second stored secret ([D16](../tdr/D16-portal-access.md), [T088](../tasks/T088-portal-client.md)) |
| R2 | Every portal request passes a deny-by-default portal allow-list. The first milestone (M11) allows only GET requests to the exact pages its tools need ([T089](../tasks/T089-portal-allow-list.md)) |
| R3 | A hard deny list blocks the pages that show credentials or change state, whatever any allow rule says: `BusReservation.aspx`, `GermanPlacementReservation.aspx`, `AccountAccess.aspx`, everything under `/WWW/AdmissionApplication/`, and every submit, register, upload, pay, print or remove action. A blocked request is always a bug, as on the CMS ([T089](../tasks/T089-portal-allow-list.md)) |
| R4 | Portal requests count against the same per-user and global rate limits as CMS requests, and the kill switch stops them too ([T088](../tasks/T088-portal-client.md)) |
| R5 | `get_my_schedule(day?)` returns the student's weekly timetable or one day of it ([T090](../tasks/T090-get-my-schedule.md)) |
| R6 | `get_attendance_warnings` returns each course with an attendance warning and its level (1, 2 or 3 = course dropped) ([T091](../tasks/T091-get-attendance-warnings.md)) |
| R7 | `get_exam_seats` returns each published exam with day, date, start, end, hall, seat and exam type ([T092](../tasks/T092-get-exam-seats.md)) |
| R8 | `get_midterm_results` returns the midterm percentage per course, only when the student turned on grade access ([T093](../tasks/T093-get-midterm-results.md)) |
| R9 | Grades need the student's **consent at sign-in**: the grades box is ticked when the page opens and the student can untick it (opt-out, [T109](../tasks/T109-tool-annotations-grades-default.md)); grade access is on only when the box is sent ticked, and turning it off deletes cached grades. Grade pages are never requested for a student who hasn't turned them on ([T093](../tasks/T093-get-midterm-results.md)) |
| R10 | `get_pending_evaluations` returns the staff and course evaluations the student still has to do, and says the transcript stays locked until they are done ([T094](../tasks/T094-get-pending-evaluations.md)) |
| R11 | `get_portal_service_status` returns whether each seasonal service is open and, when closed, the portal's own reason ([T095](../tasks/T095-get-portal-service-status.md)). The remarking page's "Session expired" banner doesn't make it closed: T095 Q2 revised: banner is a hidden JS template (live check 2026-12-21). A loaded page with the banner hidden is open; a visible banner is "unknown" |
| R12 | Portal data is cached per user only, never shared between students, with short TTLs and `refresh: true`, like CMS pages ([D16](../tdr/D16-portal-access.md)) |
| R13 | The privacy page lists the portal data the server reads and caches, and the grades box, ticked by default with opt-out ([P08](P08-privacy-and-trust.md)) |
| R14 | Postback-based tools (per-course grades, per-session attendance, transcript and GPA, previous-semester grades) are built only if [D16](../tdr/D16-portal-access.md) accepts read-only postbacks, after a supervised check of their page layouts (milestone M12, [T096](../tasks/T096-portal-postback-rule.md) to [T100](../tasks/T100-get-previous-semester-grades.md)) |

## Non-goals

- **University email.** Webmail is Microsoft 365 (Exchange Online) in GIU's managed tenant. The only route is Microsoft Graph with the university's admin consent; NTLM, the NT hash and IMAP don't work. Out of scope unless GIU IT approves it ([D16](../tdr/D16-portal-access.md#out-of-scope)).
- **Any state-changing action.** No registration, reservation, request, upload, evaluation submission, payment or printing. The server stays read-only ([P08](P08-privacy-and-trust.md) R6).
- **The reservation pages** (bus and German placement) and the account access page: never opened, because they show credentials for another system.
- **Online assessments** on `assessment.giu-uni.de`. The portal hands off with a short-lived token that is probably bound to the client IP. A later candidate that needs its own decision.
- Fee balance, announcements and advising: not on the portal. The full final-exam timetable is not on the portal either; only the student's own seats are.
- The GIU intranet: it doesn't answer from outside the campus.
- Showing or caching another student's data, or another group's timetable in M11 (it needs a postback).

## Acceptance criteria

- [ ] With the fake portal, each M11 tool answers its user story and follows the [MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions).
- [ ] Tests prove that no request outside the portal allow-list is sent, and that every deny-list page is blocked even if an allow rule would match it.
- [ ] A student without grade access gets no grade data, and no grade page is requested for them (test).
- [ ] The isolation suite covers every portal tool ([T050](../tasks/T050-isolation-test-suite.md)).
- [ ] The opt-in live smoke test reads each M11 page with the owner's account and stores nothing.
- [ ] The privacy page lists the portal data and the grades box (ticked by default, opt-out).

## Open questions

| # | Question | Suggested answer |
|---|---|---|
| Q1 | Does GIU's acceptable-use policy cover reading the portal (and the assessment host) the way the server reads the CMS? | The owner checks before M11 is released to students. Same stance as the CMS: an independent, read-only student project, disclosed on the privacy page ([P08](P08-privacy-and-trust.md) R4) |
| Q2 | Should grades be a separate opt-in, and how does it fit [P08](P08-privacy-and-trust.md)? | Yes: a "Let my assistant read my grades" box on the consent page, stored per user; to change it, reconnect. Since [T109](../tasks/T109-tool-annotations-grades-default.md) (owner decision, 2026-12-21) the box is ticked when the page opens and the student can untick it. Add it to P08's stored-data table ([T093](../tasks/T093-get-midterm-results.md) Q1) |
| Q3 | Should the plain-text credentials on the reservation pages be reported to GIU IT? | Yes, a short private report from the owner, without any real values. It doesn't block this PRD: the pages are on the deny list either way ([D16](../tdr/D16-portal-access.md) open point 4) |
| Q4 | Are the full exam timetable and announcements only on the CMS or the intranet? | Treat them as out of scope for the portal. `get_exam_seats` says the full timetable is on the CMS when no seats are published |
| Q5 | Is the online assessment host worth adding later, given its token is probably bound to the client IP? | Not now. Revisit after M12 with its own decision |
| Q6 | Should the makeup (failed courses) page and the request status pages (excuses, remarking) get tools? | Later candidates, GET only. Add them as tasks after M11 ships if students ask for them |

## Related

- TDRs: [D16](../tdr/D16-portal-access.md) (portal access), [D01](../tdr/D01-http-scraping-with-ntlm.md) (NTLM login), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md) (vault), [D08](../tdr/D08-read-only-request-allow-list.md) (CMS allow-list)
- PRDs: [P07](P07-student-login-and-onboarding.md) (login), [P08](P08-privacy-and-trust.md) (privacy)
- Tasks: [T088](../tasks/T088-portal-client.md) to [T100](../tasks/T100-get-previous-semester-grades.md)
- Roadmap: [M11 and M12](../engineering/roadmap.md#m11-student-portal)
