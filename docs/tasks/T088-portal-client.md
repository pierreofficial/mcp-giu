---
id: T088
title: Portal client and session
status: In Progress
milestone: M11
related_prds: [P11, P07]
related_decisions: [D16, D04, D01, D09]
depends_on: [T089]
pr: ""
issue: 186
---

# T088: Portal client and session

**Related:** [P11](../prd/P11-student-portal.md) (R1, R4), [D16](../tdr/D16-portal-access.md) (decisions 1–3, 8, 9), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D01](../tdr/D01-http-scraping-with-ntlm.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [security: lockout protection](../engineering/security.md#lockout-protection), [security: logging rules](../engineering/security.md#logging-rules), [testing: live smoke test](../engineering/testing.md#live-smoke-test)  
**Depends on:** [T089](T089-portal-allow-list.md)

## What

A portal HTTP client that reads `portal.giu-uni.de` as the student, with the credentials already in the vault, and one reused portal session per student.

## Why

Every M11 tool needs it. The portal has its own quirks (a first-request redirect, downlevel markup for unknown browsers, closed-service redirects) that belong in one place, not in each tool ([D16](../tdr/D16-portal-access.md)).

## How

1. Add the client in the place decided in Q1, built like `CmsClient` ([T008](T008-cms-ntlm-client.md)): a `requests` session with `HttpNtlmAuth` from the username and NT hash, and every request sent through an adapter that runs the portal `check_request` ([T089](T089-portal-allow-list.md)) and the kill switch first.
2. Send the browser `User-Agent` decided in Q6 on every request.
3. On a new session, send `GET /` once and follow the redirect to `/GIUb/EXTStudent/Home.aspx` before the first page request.
4. Turn a redirect to `/WWW/SystemMessage.aspx` into a `PortalServiceClosed` result with the `err` reason taken from the `Location` header (decoded, at most 200 characters), without following it.
5. Keep one portal session per student next to their CMS session in the session pool ([T009](T009-user-context-session-pool.md)), using the same credential source. An expired session logs in again from the vault.
6. Count every portal request, including the bootstrap and redirect hops, against the same per-user `RateLimiter` ([T010](T010-per-user-rate-limiter.md)) and the global cap ([T059](T059-global-cms-cap.md)) as CMS requests.
7. Never retry a 401. Handle it as decided in Q2.
8. Map failures to the error codes decided in Q4 ([design-system: errors](../engineering/design-system.md#errors)).
9. Log `portal_*` events with the method and path only: never a page body, form field, query string or token.
10. Extend the opt-in live smoke test ([T013](T013-live-smoke-test.md)): with `GIU_LIVE=1`, log in to the portal **with the NT hash** and read `Home.aspx`, storing nothing. Record the result in Q5.
11. Add a "Student portal" section to [cms-reference](../engineering/cms-reference.md) with the page map, the quirks and the table IDs from the 2026-12-20 survey (no personal values), and list the portal client in [architecture](../engineering/architecture.md).

## Acceptance criteria

- [ ] With a fake portal transport, a new session sends `GET /` before the first page, and a warm session doesn't (test).
- [ ] Every request carries the browser `User-Agent` (test).
- [ ] A `SystemMessage.aspx` redirect returns "service closed" with its reason, and the redirect is not followed (test).
- [ ] A request the portal allow-list rejects is never sent (test).
- [ ] A 401 is not retried and is handled as decided in Q2 (test).
- [ ] Portal and CMS requests share one per-user budget: 20 CMS requests and 10 portal requests in a minute use up the 30 (test).
- [ ] With the kill switch on, no portal request is sent (test).
- [ ] Logs from a portal request contain no body, form field or query string (test).
- [ ] The live smoke test logs in to the portal with the NT hash, and the result is recorded in Q5.
- [ ] cms-reference has the portal section; architecture lists the portal client.

## Blockers

[D16](../tdr/D16-portal-access.md) is Proposed and must be accepted for decisions 1–3, 8 and 9. [T089](T089-portal-allow-list.md), and the open questions below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Where does the portal code live? Suggested: a new `giu_cms_mcp/portal/` package (client, allow-list, parsers) that reuses the session pool, rate limiter and kill switch from `cms/`. | Open | |
| Q2 | What does a portal 401 do when the same hash works on the CMS (for example a student without portal access)? Suggested: never retried; the tool says "the portal refused your login"; no portal request is sent for that student for 1 hour; the vault is **not** invalidated. A CMS 401 keeps invalidating as today. | Open | |
| Q3 | Does the portal get its own kill switch? Suggested: yes, a `PORTAL_PAUSED` setting and database flag, next to the existing switch, which keeps stopping both. | Open | |
| Q4 | Which error codes? Suggested: reuse `auth_invalid`, `rate_limited`, `cms_paused` and `layout_changed`; add `portal_unavailable` (no answer) and `service_closed` (with the portal's reason). | Open | |
| Q5 | Does NT-hash login work on the portal ([D16](../tdr/D16-portal-access.md) open point 2)? Suggested: the owner checks with the live smoke test before any M11 tool is built. If it fails, D16 is revisited. | Open | |
| Q6 | Which `User-Agent`? Suggested: a current desktop Chrome string kept in one setting, the same for every student. | Open | |
