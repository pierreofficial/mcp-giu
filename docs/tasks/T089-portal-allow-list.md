---
id: T089
title: Portal allow-list and deny list
status: In Review
milestone: M11
related_prds: [P11, P08]
related_decisions: [D16, D08]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/200"
issue: 187
---

# T089: Portal allow-list and deny list

**Related:** [P11](../prd/P11-student-portal.md) (R2, R3), [D16](../tdr/D16-portal-access.md) (decisions 4, 5), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [security: request allow-list](../engineering/security.md#request-allow-list), [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests)

## What

One deny-by-default gate that every outgoing portal request must pass, with a hard deny list checked before any allow rule.

## Why

The portal has pages that show credentials for another GIU system in plain text and many pages that change state (registration, reservation, upload, payment). The server must never open them, even through a bug ([D16](../tdr/D16-portal-access.md)).

## How

1. Add a portal `check_request(method, url, headers, body)` with the same shape as the CMS one ([T007](T007-cms-request-allow-list.md)): raise `BlockedRequestError`, count it, log the method and path only, and fire the blocked-request alert ([T062](T062-metrics-and-alerts.md)).
2. Normalise the path before matching as decided in Q3.
3. Check the **deny list** first. It wins over every allow rule:
   - `BusReservation.aspx` and `GermanPlacementReservation.aspx`, anywhere in the path;
   - `AccountAccess.aspx` and everything under `/WWW/AdmissionApplication/`;
   - `Integration/AssessmentIntegration.aspx`;
   - any body or query field that names a button or submit (`btnSubmit`, `Buttonremove`, `btnUpload`, `Commit`, `Register`, `Pay Now`, `Print`), and any multipart body;
   - any host other than `portal.giu-uni.de`, including `assessment.giu-uni.de`.
4. Then allow only:
   - `GET /`, `GET /GIUb/Default.aspx` and `GET /GIUb/EXTStudent/Home.aspx` (session bootstrap);
   - `GET` on the exact pages the M11 tools read: `GroupSchedule_m.aspx`, `ClassAttendance_ViewStudentAttendance_b.aspx`, `CheckGrade_m.aspx`, `ViewExamSeat_m.aspx`, `EvaluateStaff_m.aspx`, `EvaluateCourse_m.aspx`, and the service pages listed in [T095](T095-get-portal-service-status.md).
5. Block every postback (`__VIEWSTATE`, `__EVENTTARGET`, `__EVENTVALIDATION` and the other fields the CMS list blocks), every other method, and every query string that carries a `__` field.
6. Document the list in [security](../engineering/security.md#request-allow-list) and in the cms-reference portal section.

## Acceptance criteria

- [x] Each deny-list entry is blocked, also with a different case, percent-encoding, a trailing `/`, `..` or a `;` path parameter, and also when the same URL would match an allow rule (tests). Evidence: `test_denied_pages_are_blocked_in_every_form` (with an allow-list that allows every path) and `test_denied_pages_are_blocked_with_the_real_allow_list` in `tests/unit/test_portal_allow_list.py` pass; each also tries double encoding and the name in the query.
- [x] Each allowed GET passes; the same paths with `POST`, `PUT` or a method-override header are blocked (tests). Evidence: `test_allowed_gets_pass`, `test_allowed_pages_pass_after_normalisation`, `test_allowed_paths_with_another_method_are_blocked` and `test_allowed_paths_with_a_method_override_are_blocked` pass.
- [x] A request to `assessment.giu-uni.de` or any other host is blocked (test). Evidence: `test_other_hosts_and_schemes_are_blocked` passes.
- [x] A body or query with any postback or button field is blocked (test). Evidence: `test_query_with_a_button_or_postback_field_is_blocked`, `test_body_with_a_button_or_postback_field_is_blocked` and `test_multipart_bodies_are_blocked` pass.
- [x] A blocked request raises, is counted, logs only the method and path, and fires the alert (test). Evidence: `test_a_blocked_request_raises_is_counted_and_logs_method_and_path_only` and `test_a_blocked_portal_request_alerts_with_its_own_rule` (`tests/unit/test_alerts.py`) pass.
- [x] security.md and cms-reference list the portal rules. Evidence: [security: request allow-list](../engineering/security.md#request-allow-list) and [cms-reference: student portal](../engineering/cms-reference.md#student-portal-allowed-and-blocked-requests); the event and alert are in [operations](../engineering/operations.md#alerts).

## Blockers

None. [D16](../tdr/D16-portal-access.md) was accepted for M11 on 2026-12-20, when the owner started M11, and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Is `/WWW/SystemMessage.aspx` allowed? Suggested: no. The client reads the reason from the redirect's `Location` header and never follows it. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Not allowed: the client reads the reason from the redirect's `Location` header and never follows it. |
| Q2 | Exact page paths, or a pattern like the CMS's `GET /apps/student/*.aspx`? Suggested: exact paths, because the student folder also holds the reservation, upload and payment pages. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Exact paths only. |
| Q3 | How are paths normalised? Suggested: percent-decode once, lowercase (IIS ignores case), drop a trailing `/`; reject any path with `..`, `;`, a backslash or a double-encoded character. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Percent-decode once, lowercase, drop a trailing `/`; reject any path with `..`, `;`, a backslash or a double-encoded character. |
