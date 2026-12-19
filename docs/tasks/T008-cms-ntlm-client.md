---
id: T008
title: CMS HTTP client with NTLM
status: In Review
milestone: M1
related_prds: [P07]
related_decisions: [D01, D08]
depends_on: [T006, T007]
pr: "https://github.com/pierreofficial/mcp-giu/pull/93"
issue: 9
---

# T008: CMS HTTP client with NTLM

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D01](../tdr/D01-http-scraping-with-ntlm.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: authentication](../engineering/cms-reference.md#authentication), [security: lockout protection](../engineering/security.md#lockout-protection), [security: request allow-list](../engineering/security.md#request-allow-list)  
**Depends on:** [T006](T006-config-and-secret-types.md), [T007](T007-cms-request-allow-list.md)

## What

Build the CMS client: `requests` + `requests-ntlm` (login with the password or the NT hash), run in a thread pool, every request through the allow-list, and **no retry on 401**. Every blocked request is logged (method and path only) and counted.

## Why

The CMS has no API and uses NTLM ([D01](../tdr/D01-http-scraping-with-ntlm.md)). A retried 401 can lock the student's university account.

## How

1. Wrap `requests` + `requests-ntlm` in a client class in the `cms` module; run calls in a thread pool so the async server isn't blocked.
2. Support logging in with the NT hash (verified in feasibility) and computing the NT hash from a password once.
3. Route every request through the allow-list ([T007](T007-cms-request-allow-list.md)).
4. Log every blocked request (method and path only: no query string, no body) and count it, as decided in Q1. The alert on that count is [T062](T062-metrics-and-alerts.md).
5. On 401: raise a dedicated error immediately. Never retry.
6. Find out how session expiry shows (302 to login or 401), using the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md), and record it in [cms-reference](../engineering/cms-reference.md#open-items).

## Acceptance criteria

- [x] A wrong password produces one login attempt (one NTLM authenticate message), no request after the 401, and a clear error (fake CMS test). Evidence: `test_wrong_password_sends_one_authentication_and_raises` (one type-3 message, the last of the three NTLM exchanges, then `CmsAuthError` "The CMS rejected the credentials (HTTP 401); not retried."), `test_client_sends_nothing_after_401`, `test_401_on_a_page_invalidates_the_client` and `test_password_changed_after_expiry_raises_without_retry` in `tests/unit/test_cms_client.py` pass. The fake CMS checks the NTLMv2 response against the account's NT hash, so the 401 is a real rejection (Q2).
- [x] Login with an NT hash works against the fake CMS. Evidence: `test_login_with_nt_hash`, `test_login_with_lowercase_nt_hash` and `test_login_from_password` pass; `tests/unit/test_cms_nt_hash.py` checks MD4 against the RFC 1320 vectors and the NT hash of `password`.
- [x] Every request passes the allow-list (tests assert this). Evidence: `test_every_request_and_handshake_leg_goes_through_the_allow_list` checks that each request, including each NTLM handshake leg and redirect hop, is checked before it is sent; the `fake_cms` fixture in `tests/conftest.py` runs `check_request` on every recorded request after each test.
- [x] Every blocked request is logged (method and path only) and counted (test). Evidence: `test_blocked_request_is_logged_counted_and_never_sent` and `test_blocked_redirect_hop_is_logged_counted_and_never_sent` (another host, and a `Chat` page with `__EVENTTARGET`) pass: the log line has no query string or body, `blocked_request_count()` goes up by one, and the fake CMS receives nothing.
- [x] Session-expiry behaviour is documented in cms-reference. Evidence: a live check on 2026-12-19 under the live-cms-testing skill (three GETs on `/` and `HomePageStn.aspx`, no 401 at the end) showed that after 26 minutes idle the next request got `401` → `401` (NTLM challenge) → `200`, never a 302 to a login page. Recorded in [cms-reference: authentication](../engineering/cms-reference.md#authentication) and error-page rule 4; the open item is removed. `test_expired_session_is_answered_by_one_handshake` covers it with the fake CMS.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which task logs, counts and alerts on a blocked request? [security](../engineering/security.md#request-allow-list) asks for all three, and [T007](T007-cms-request-allow-list.md) only raises the error. | Answered | Split: T008 logs every blocked request (method and path only) and counts it; [T062](T062-metrics-and-alerts.md) adds the alert. (2026-12-19) |
| Q2 | "A wrong password produces exactly one request" can't hold with NTLM: a login takes three exchanges (anonymous → 401, negotiate → challenge, authenticate → 401), and only the authenticate message is a login attempt that counts towards lockout. What should the criterion say? | Answered | One login attempt (one NTLM authenticate message), no request after the 401, and a clear error. (2026-12-19) |
