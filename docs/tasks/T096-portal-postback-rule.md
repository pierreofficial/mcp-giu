---
id: T096
title: Read-only portal postback rule
status: Blocked
milestone: M12
related_prds: [P11, P08]
related_decisions: [D16, D08]
depends_on: [T088, T089]
pr: ""
issue: 194
---

# T096: Read-only portal postback rule

**Related:** [P11](../prd/P11-student-portal.md) (R14, user story 7), [D16](../tdr/D16-portal-access.md) (read-only postbacks, open points 1 and 5), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [security: request allow-list](../engineering/security.md#request-allow-list), [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests)  
**Depends on:** [T088](T088-portal-client.md), [T089](T089-portal-allow-list.md)

## What

If [D16](../tdr/D16-portal-access.md) accepts read-only postbacks (recommended option C), the portal allow-list accepts a POST only when it is an exact, reviewed dropdown selection, built by the portal client from the page it just read.

## Why

Per-course grades, per-session attendance, the transcript and previous-semester grades are only shown after choosing from a dropdown. Every postback is blocked today ([D16](../tdr/D16-portal-access.md)).

## How

1. The owner decides the postback option (Q1) and D16 is updated. With option A, this task and M12 close as "won't do".
2. Supervised layout check (Q2): the owner opens each detail page once with their own account (one GET and one selection) and notes the fields and table IDs. The saved HTML stays outside the repository; the M12 tools' fixtures are synthetic copies of the structure with fake values. Record the layouts in the cms-reference portal section.
3. Add the allowed postbacks as exact `(page path, __EVENTTARGET)` pairs: `(CheckGrade_m.aspx, smCrsLst)`, `(ClassAttendance_ViewStudentAttendance_b.aspx, DDL_Courses)`, `(Transcript_m.aspx, stdYrLst)` and the two chained dropdowns on `CheckGradePreviousSemester_m.aspx` (names confirmed in step 2).
4. Add a `select(page, target, value)` call to the portal client that:
   - reads the page with GET first (in the same session);
   - takes `__VIEWSTATE`, `__VIEWSTATEGENERATOR` and `__EVENTVALIDATION` from that page, with an empty `__EVENTARGUMENT`;
   - checks that `value` is one of the dropdown's `<option>` values;
   - sends a body with exactly those fields and the dropdown field, nothing else.
5. Extend the portal `check_request` so a POST passes only with an allowed pair and exactly that field set. The deny list keeps winning.
6. Update [security](../engineering/security.md#request-allow-list), cms-reference and D16.

## Acceptance criteria

- [ ] D16 records the decision, and the layouts are recorded in cms-reference.
- [ ] Each allowed pair passes with the exact field set (test).
- [ ] Blocked (tests): an extra field of any kind, a button or submit field, an unknown `__EVENTTARGET`, an allowed target on another page, a value not in the page's options, a POST with no GET before it in the session, the second chained step without the first, and any deny-list page.
- [ ] A blocked postback is counted, logged with the method and path only, and alerts (test).
- [ ] The CMS allow-list is unchanged (its tests still pass).

## Blockers

[D16](../tdr/D16-portal-access.md) open point 1 (the postback decision) and open point 5 (the supervised layout check). [T088](T088-portal-client.md), [T089](T089-portal-allow-list.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are read-only postbacks allowed, and how ([D16](../tdr/D16-portal-access.md) options A–D)? Suggested: option C, the strict per-page allow-list of exact postbacks with no button or other fields. | Open | |
| Q2 | Who does the supervised layout check, and when? Suggested: the owner, once at the start of M12, with their own account, keeping the HTML outside the repository. | Open | |
| Q3 | What if the portal rejects a body without the page's other fields (event validation)? Suggested: that pair stays blocked; other fields are never added. | Open | |
| Q4 | How does a postback count against the rate limit? Suggested: as one request, like any other; a postback tool costs at least two (GET and POST). | Open | |
