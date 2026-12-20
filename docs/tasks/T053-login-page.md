---
id: T053
title: Login and consent page
status: In Review
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T052]
pr: "https://github.com/pierreofficial/mcp-giu/pull/121"
issue: 54
---

# T053: Login and consent page

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [design-system: login and consent page](../engineering/design-system.md#login-and-consent-page)  
**Depends on:** [T052](T052-oauth-authorization-server.md)

## What

Build the login and consent page in the OAuth flow: username and password, the plain-words risk explanation and privacy link, one NTLM check, "wrong username or password" on 401.

## Why

This is where students connect ([P07](../prd/P07-student-login-and-onboarding.md) R2, R3).

## How

1. Follow [design-system](../engineering/design-system.md#login-and-consent-page): simple, accessible, mobile-first, ready for English and Arabic.
2. Check credentials with exactly one CMS request; never retry a 401.
3. On success, hand off to the vault ([T054](T054-nt-hash-vault.md)).
4. The password is never logged or stored.

## Acceptance criteria

- [x] A wrong password shows the error after exactly one CMS request (test). `tests/unit/test_login_page.py::test_a_wrong_password_is_one_cms_login_and_is_not_retried`: the fake CMS answers 401, the page shows "Wrong username or password.", the CMS saw exactly one NTLM authentication and nothing after its 401, and nothing was completed. `CmsCredentialCheck` sends a single request, and blocked, empty or overlong attempts send none (`test_a_blocked_attempt_never_reaches_the_cms`, `test_empty_fields_are_errors_without_a_cms_request`, `test_overlong_input_is_refused_without_a_cms_request`). A live check against the real CMS with a valid account was accepted in one request.
- [x] The page passes an accessibility check and works on a phone-sized screen. axe-core 4.x (WCAG 2.0/2.1/2.2 A and AA plus best practices) in Microsoft Edge found 0 violations and 0 items to review on the form, the empty-submit errors, "wrong username or password" and the expired page, at 320 × 640 (touch), 375 × 667 (dark colour scheme) and 1280 × 800. At every size there is no horizontal scroll and every button and input is at least 44 px high. Focus moves to the error summary, whose links go to the fields; the page works by keyboard and with JavaScript off. `test_the_page_is_accessible_by_construction` keeps the structure (labels, `autocomplete`, `aria-describedby`, `lang`/`dir`, the error summary) under test.
- [x] The password never appears in logs (test). `test_the_password_is_never_logged_or_stored` fails once and then signs in, logging at DEBUG level, and checks that neither password, the NT hash nor the username appear in any log record, and that neither password nor the NT hash appear in the pages, the completed grant or the login page's own state. The vault's input, `SignedInStudent`, has no password field. Over HTTP, `tests/integration/test_oauth.py::test_an_mcp_client_connects_refreshes_and_disconnects_over_http` signs in through the real form and checks that the password, the NT hash and the username are in neither the logs nor the database.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| 1 | Which `user_id` does a sign-in get before the vault exists? | Answered | A random ID per connection (`UnsavedConnections`), a placeholder. [T054](T054-nt-hash-vault.md) uses the `users` row found by the keyed username hash; an unkeyed hash of the username was rejected because it identifies the student. |
| 2 | How is a sign-in request tied to the student's browser? | Answered | A per-request random token in an `HttpOnly`, `SameSite=Lax` cookie and the same token in a hidden field ([security](../engineering/security.md#login-page-protection)). `Lax`, not `Strict`, so reloading the page after the cross-site redirect from the AI app still works. |
| 3 | Arabic strings and choosing the language from `Accept-Language` | Open | The page is ready (`strings/<lang>.json`, `lang`/`dir`, logical CSS properties); the Arabic text needs a translator. |
| 4 | "Service paused" when the kill switch is on | Open | Needs [T060](T060-kill-switch.md)'s `KillSwitch`; the string is in the design system. |
