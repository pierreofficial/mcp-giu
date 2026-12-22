---
id: T088
title: Portal client and session
status: Done
milestone: M11
related_prds: [P11, P07]
related_decisions: [D16, D04, D01, D09]
depends_on: [T089]
pr: "https://github.com/pierreofficial/mcp-giu/pull/201"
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

- [x] With a fake portal transport, a new session sends `GET /` before the first page, and a warm session doesn't (`test_first_get_bootstraps_the_session_then_reads_the_page`, `test_a_warm_session_reads_the_page_directly`).
- [x] Every request carries the browser `User-Agent` (`test_every_request_carries_the_configured_user_agent`).
- [x] A `SystemMessage.aspx` redirect returns "service closed" with its reason, and the redirect is not followed (`test_a_closed_service_is_reported_and_its_message_page_never_opened`, `test_closed_reason_is_cleaned_and_shortened`).
- [x] A request the portal allow-list rejects is never sent (`test_a_page_off_the_allow_list_is_never_sent`, `test_a_redirect_off_the_allow_list_is_never_followed`; the `fake_portal` fixture also checks every recorded request against the allow-list).
- [x] A 401 is not retried and is handled as decided in Q2 (`test_a_401_is_not_retried_and_stops_the_client`, `test_a_portal_401_pauses_that_student_for_an_hour_only`, `test_reconnecting_lifts_the_portal_pause`).
- [x] Portal and CMS requests share one per-user budget: 20 CMS requests and 10 portal requests in a minute use up the 30 (`test_portal_and_cms_requests_share_one_rate_limit`). Portal requests also pass a global cap of their own, one slot per hop ([T059](T059-global-cms-cap.md), [operations](../engineering/operations.md#rate-limits)).
- [x] With the kill switch on, no portal request is sent (`test_either_kill_switch_stops_every_request`, `test_the_process_portal_switch_is_used_by_default`).
- [x] Logs from a portal request contain no body, form field or query string (`test_logs_name_the_path_only`).
- [x] The live smoke test logs in to the portal with the NT hash, and the result is recorded in Q5 (`tests/live/test_live_portal.py::test_the_portal_accepts_the_nt_hash_login`, passed on 2026-12-20).
- [x] cms-reference has the portal section; architecture lists the portal client.

## Blockers

None. [D16](../tdr/D16-portal-access.md) was accepted for M11 on 2026-12-20, when the owner started M11; [T089](T089-portal-allow-list.md) is built (in review), and the open questions are answered.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Where does the portal code live? Suggested: a new `giu_cms_mcp/portal/` package (client, allow-list, parsers) that reuses the session pool, rate limiter and kill switch from `cms/`. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. `portal/client.py` (`PortalClient`) and `portal/kill_switch.py` next to T089's `portal/allow_list.py`; the session pool in `cms/session_pool.py` keeps each student's portal session (`portal_get`), and tools call `UserContext.portal_get(path)`. |
| Q2 | What does a portal 401 do when the same hash works on the CMS (for example a student without portal access)? Suggested: never retried; the tool says "the portal refused your login"; no portal request is sent for that student for 1 hour; the vault is **not** invalidated. A CMS 401 keeps invalidating as today. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. `auth_invalid` with "The student portal refused your login, so the server won't try it again for an hour. Your CMS connection is not affected."; the pause is per student and in memory (`PORTAL_AUTH_PAUSE_SECONDS`), lifted when the student reconnects. [T122](T122-password-stopped-alert.md) replaced the hour with `users.portal_auth_failed_at`: no portal login from either process until the student signs in again. |
| Q3 | Does the portal get its own kill switch? Suggested: yes, a `PORTAL_PAUSED` setting and database flag, next to the existing switch, which keeps stopping both. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. `PORTAL_PAUSED` environment override and the `portal_paused` settings row, flipped with `mcp-giu kill-switch --portal on` (`off`, `status`); events `portal_switch_on` (alerted), `portal_switch_off`, `portal_request_paused` ([operations](../engineering/operations.md#portal-kill-switch)). |
| Q4 | Which error codes? Suggested: reuse `auth_invalid`, `rate_limited`, `cms_paused` and `layout_changed`; add `portal_unavailable` (no answer) and `service_closed` (with the portal's reason). | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Mapped by `portal_errors()` in `tools/output.py` ([design-system](../engineering/design-system.md#errors)). |
| Q5 | Does NT-hash login work on the portal ([D16](../tdr/D16-portal-access.md) open point 2)? Suggested: the owner checks with the live smoke test before any M11 tool is built. If it fails, D16 is revisited. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. **It works**: with the owner's account and the NT hash, `GET /` `302`, `GET /GIUb/Default.aspx` `302`, `GET /GIUb/EXTStudent/Home.aspx` `200` (checked 2026-12-20 before the client was built, then with the live smoke test). Nothing stored. |
| Q6 | Which `User-Agent`? Suggested: a current desktop Chrome string kept in one setting, the same for every student. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. `DEFAULT_PORTAL_USER_AGENT` in `config.py`, overridable with `PORTAL_USER_AGENT` ([dev-setup](../engineering/dev-setup.md#environment-variables)). |