---
id: T095
title: get_portal_service_status tool
status: In Review
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: "https://github.com/pierreofficial/mcp-giu/pull/206"
issue: 193
---

# T095: get_portal_service_status tool

**Related:** [P11](../prd/P11-student-portal.md) (R11, user story 6), [D16](../tdr/D16-portal-access.md) (decisions 2, 4, 5)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T088](T088-portal-client.md)

## What

`get_portal_service_status(service?)` says whether each seasonal portal service is open and, when closed, gives the portal's own reason.

## Why

Students ask "Is change-group open?" or "Can I register for summer courses yet?" many times each season ([P11](../prd/P11-student-portal.md) user story 6).

## How

1. Read each service page with GET only. A redirect to `SystemMessage.aspx` means closed, with its reason ([T088](T088-portal-client.md)); a normal page means open. Nothing on the page is clicked or submitted.
2. Services: change group (`ChangeGroupRequest_m.aspx`), summer language courses (`SummerLanguageCoursesRegistration_m.aspx`), electives (`Electives/StudentElevtivesSelection.aspx`), major declaration (`MajorDeclarationV2.aspx`), thesis topic upload (`UploadThesisTopicFile_m.aspx`), summer registration (`Summer/Registration_m.aspx`), exam excuse (`ExamExcuseFinal.aspx`, `ExamExcuse_m.aspx`) and remarking (`StudentRemarkingRequest.aspx`).
3. With `service`, read that one page. Without it, read them all as decided in Q1.
4. Treat the remarking page's banner as decided in Q2.
5. Cache per user with the TTL from Q3; `refresh: true`. A closed result is not an error, so it is cached like a page.
6. Synthetic fixtures (open page, closed redirect for each service); isolation suite; tool lists.

## Acceptance criteria

- [x] Each service reports open or closed with its reason from the fixtures (test). Evidence: `tests/unit/test_portal_service_status.py` checks each of the 9 pages closed (the reason from the `SystemMessage.aspx` redirect) and open, both exam-excuse rows, summer registration closed when every round says "not currently available", and the remarking banner hidden (open) or visible ("unknown", without the banner text).
- [x] No POST is ever sent, and no request goes outside the allow-list (test). Evidence: the full-check test asserts every recorded request is a GET, and the `fake_portal` fixture checks every recorded request against the portal allow-list at teardown. The live check (2026-12-21) found all 9 pages under `/GIUb/EXTStudent/`, as [T089](T089-portal-allow-list.md) allows, so the allow-list is unchanged.
- [x] A full check stays within the per-user rate limit, as decided in Q1 (test). Evidence: `test_a_full_check_stays_within_the_rate_limit`: a cold full check uses at most the burst of 10, shows the rest as "Not checked", and the next call reads only those.
- [x] Cache and `refresh: true` work (test); the isolation suite covers the tool. Evidence: `test_the_answer_is_cached_closed_too_until_refresh` (15-minute TTL, closed results cached too, `refresh: true` reads again); `test_get_portal_service_status` in `tests/integration/test_isolation.py` gives each student a different closed reason on their own fake portal.

## Notes

- Live check, 2026-12-21, with the owner's account, GET only: change group, summer language courses, electives, major declaration and thesis topic upload redirected to `SystemMessage.aspx` with a reason. Summer registration, both exam-excuse pages and remarking loaded.
- Summer registration loads even when closed: each round has a label such as "Registration for Round 1 is not currently avaliable, deadline reached". The tool reports it closed, with those labels as the reason, when every round says so; otherwise open, with the labels as details.
- The exam-excuse pages are reported as two rows, "Final exam excuse" and "Midterm exam excuse"; `service: "exam-excuse"` reads both. Their "No Courses Found" label is shown as a detail.
- [D16](../tdr/D16-portal-access.md) decision 6 (closed results are not cached) covers the `service_closed` error other portal tools raise. For this tool a closed service is a normal answer (Q4), cached as decided in Q3.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | A full check is up to 9 requests. How is it bounded? Suggested: allowed (the burst is 10), cached for the TTL, and the tool description tells the assistant to pass `service` when the student asks about one. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Allowed, cached for the TTL, and the tool description says to pass `service`. A cold full check also needs the 3 login hops, so 12 requests: the tool stops before the limit, shows the rest as "Not checked" (not cached) and asks to try again in a minute; the next call reads only those. |
| Q2 | The remarking page showed a "Session expired" banner in the survey. What does it mean? Suggested: until a supervised check explains it, report the remarking service as "unknown" with the banner text, never as open. | Answered | Q2 revised: banner is a hidden JS template (live check 2026-12-21). The banner (`#divSessionExpired`) is in every load with `display: none` and is shown only by the page's script when a submit fails. Decided by the owner through the M11 coordinator: a loaded page with the banner hidden is open, like the other services; a visible banner is "unknown" with a neutral note, never the banner text. |
| Q3 | Cache TTL? Suggested: 15 minutes. Closed results the same. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. 15 minutes, closed results the same. |
| Q4 | Is the "service closed" result a new error code ([T088](T088-portal-client.md) Q4)? Suggested: no, for this tool it is a normal answer. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. No: for this tool a closed service is a normal answer with the portal's reason. |