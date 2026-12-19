---
id: T008
title: CMS HTTP client with NTLM
status: Ready
milestone: M1
related_prds: [P07]
related_decisions: [D01, D08]
depends_on: [T006, T007]
pr: ""
issue: 9
---

# T008: CMS HTTP client with NTLM

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D01](../tdr/D01-http-scraping-with-ntlm.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: authentication](../engineering/cms-reference.md#authentication), [security: lockout protection](../engineering/security.md#lockout-protection)  
**Depends on:** [T006](T006-config-and-secret-types.md), [T007](T007-cms-request-allow-list.md)

## What

Build the CMS client: `requests` + `requests-ntlm` (login with the password or the NT hash), run in a thread pool, every request through the allow-list, and **no retry on 401**.

## Why

The CMS has no API and uses NTLM ([D01](../tdr/D01-http-scraping-with-ntlm.md)). A retried 401 can lock the student's university account.

## How

1. Wrap `requests` + `requests-ntlm` in a client class in the `cms` module; run calls in a thread pool so the async server isn't blocked.
2. Support logging in with the NT hash (verified in feasibility) and computing the NT hash from a password once.
3. Route every request through the allow-list ([T007](T007-cms-request-allow-list.md)).
4. On 401: raise a dedicated error immediately. Never retry.
5. Find out how session expiry shows (302 to login or 401), using the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md), and record it in [cms-reference](../engineering/cms-reference.md#open-items).

## Acceptance criteria

- [ ] A wrong password produces exactly one request and a clear error (fake CMS test).
- [ ] Login with an NT hash works against the fake CMS.
- [ ] Every request passes the allow-list (tests assert this).
- [ ] Session-expiry behaviour is documented in cms-reference.

## Blockers

None.

## Open questions

None.
