---
id: T107
title: Server links to the website
status: In Review
milestone: M13
related_prds: [P12, P07, P08]
related_decisions: [D17]
depends_on: [T070]
pr: "https://github.com/pierreofficial/mcp-giu/pull/257"
issue: 235
---

# T107: Server links to the website

**Related:** [P12](../prd/P12-public-website.md), [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [design-system: components](../engineering/design-system.md#components), [design-system: login and consent page](../engineering/design-system.md#login-and-consent-page)  
**Depends on:** [T070](T070-privacy-and-risk-page.md)

## What

Make the MCP server's own pages point to the website:

- the footer and privacy links on the login, consent and disconnect pages go to the website's privacy page;
- the footer links to the website's home page;
- the server's `/privacy` and `/` redirect to the website.

The website's address comes from a new setting.

## Why

[P12](../prd/P12-public-website.md) R6 and R14. The login page links `/privacy` on the server (`PRIVACY_PATH` in `src/giu_cms_mcp/web/login.py`, also used by `web/disconnect.py`), a page that was never built; the privacy page now lives on the website ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md), [T070](T070-privacy-and-risk-page.md)). A student who opens the server's address in a browser should land on the website, not on an error.

## How

1. Add a setting `SITE_URL` to the web settings in `giu_cms_mcp.web.app`, next to `PUBLIC_URL` and parsed the same way: scheme and host only, no path. An invalid value stops startup with a clear message. When it is unset (local development), the pages leave the website links out and the two redirects in step 3 aren't added. Add it to the container app in `infra/` and `infra/production.bicepparam` (the `*.azurestaticapps.net` address first; [T108](T108-website-custom-domain.md) changes it to the domain) and to [operations](../engineering/operations.md#website).
2. Replace `PRIVACY_PATH` with `<SITE_URL>/privacy/`, keeping the fragments (`#password`), in the login, consent and disconnect pages. Add a footer link "About GIU MCP" to `<SITE_URL>/`. Add the English and Arabic strings to `web/strings/en.json` and `ar.json` (the test for matching keys covers them). The website itself is English only; the Arabic pages say so next to the link ("in English").
3. Add `GET /privacy` and `GET /` routes on the server (today neither exists, so both answer 404) that redirect to `<SITE_URL>/privacy/` and `<SITE_URL>/` with `302`. Use `302`, not `301`, so a later change of `SITE_URL` isn't cached by browsers. `/mcp`, the OAuth routes, `/disconnect` and `/healthz` don't change.
4. Check the pages' Content Security Policy: links to another origin need no change, and the CSP must not gain any new source.
5. Update [design-system](../engineering/design-system.md#components) (footer) and [architecture](../engineering/architecture.md) (the server no longer serves a privacy page).

## Acceptance criteria

- [x] The login, consent and disconnect pages, in English and Arabic, link the privacy page and the home page on `SITE_URL`; the "How this works" link keeps `#password`.
- [x] `GET /privacy` and `GET /` return `302` to the website; `/mcp`, the OAuth routes, `/disconnect` and `/healthz` behave as before (tests).
- [x] An invalid `SITE_URL` stops startup with a clear message, and `SITE_URL` is set in production (tests, Bicep).
- [x] `test_language.py` passes with the new strings.

## Blockers

None.

## Open questions

None.
