---
id: T095
title: get_portal_service_status tool
status: Blocked
milestone: M11
related_prds: [P11]
related_decisions: [D16]
depends_on: [T088]
pr: ""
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

- [ ] Each service reports open or closed with its reason from the fixtures (test).
- [ ] No POST is ever sent, and no request goes outside the allow-list (test).
- [ ] A full check stays within the per-user rate limit, as decided in Q1 (test).
- [ ] Cache and `refresh: true` work (test); the isolation suite covers the tool.

## Blockers

[T088](T088-portal-client.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | A full check is up to 9 requests. How is it bounded? Suggested: allowed (the burst is 10), cached for the TTL, and the tool description tells the assistant to pass `service` when the student asks about one. | Open | |
| Q2 | The remarking page showed a "Session expired" banner in the survey. What does it mean? Suggested: until a supervised check explains it, report the remarking service as "unknown" with the banner text, never as open. | Open | |
| Q3 | Cache TTL? Suggested: 15 minutes. Closed results the same. | Open | |
| Q4 | Is the "service closed" result a new error code ([T088](T088-portal-client.md) Q4)? Suggested: no, for this tool it is a normal answer. | Open | |
