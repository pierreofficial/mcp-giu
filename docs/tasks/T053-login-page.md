---
id: T053
title: Login and consent page
status: Ready
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T052]
pr: ""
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

- [ ] A wrong password shows the error after exactly one CMS request (test).
- [ ] The page passes an accessibility check and works on a phone-sized screen.
- [ ] The password never appears in logs (test).

## Blockers

None.

## Open questions

None.
