---
id: T132
title: Sign-in page redesign
status: In Review
milestone: M8
related_prds: [P07, P13, P08, P12]
related_decisions: [D18]
depends_on: [T131]
pr: "https://github.com/pierreofficial/mcp-giu/pull/325"
issue: 320
---

# T132: Sign-in page redesign

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [brand guidelines](../brand/brand-guidelines.md)  
**Engineering:** [design-system: web pages](../engineering/design-system.md#web-pages), [security: login page protection](../engineering/security.md#login-page-protection)  
**Depends on:** [T131](T131-connector-name-and-logo.md)

## What

The server's pages (sign-in and consent, the Telegram step, re-arm, disconnect and their messages) get the website's "sticker notebook" look and our logo, become English only (the "عربي" switch goes), and the "Notify me on Telegram" box is ticked when the sign-in page opens, shown as a prominent option with what it brings, the risk note and a link to the website's notifications page.

## Why

The owner asked (2026-12-23) for a nicer sign-in page, without the Arabic link, and for the Telegram box to be ticked when it opens. Most students sign in from a phone inside their AI app, so this page is the first thing of ours they see; it should look like the website they came from and be easy to trust.

## How

1. `web/assets/site.css` rewritten with the website's tokens (`site/src/styles/tokens.css`): grid paper, an ink-outlined white card with a hard shadow, Bricolage Grotesque, pink pill buttons, a post-it password notice, a pink error summary, visible focus, `prefers-reduced-motion` and `forced-colors` handling. Mobile first, no JavaScript needed.
2. Self-hosted font: the variable Latin Bricolage Grotesque woff2 (SIL OFL, licence next to it) and the website's horizontal logo in `web/assets/`, served from the fixed `/assets` allow-list with `nosniff`, `default-src 'none'` and an hour's cache. The pages' CSP adds `font-src 'self'`; the font is preloaded.
3. English only: `web/language.py`, `strings/ar.json` and their tests are removed; no `?lang`, `giu_lang` cookie, `Accept-Language` or `Content-Language`. `site_name` becomes "GIU MCP".
4. Telegram option (only when notifications are set up): ticked on a new form, kept as sent after an error; a tinted card with a "Free" badge, a benefit line, then the risk hint and the notifications page link, both linked with `aria-describedby`. The server flow is unchanged: a ticked box only starts the link (pending copy and code); notifications turn on when the student presses Start.
5. Docs: D18 amendment (2026-12-23), P13 R1, P08 D15, T115, design system, security, P12, D17.

## Acceptance criteria

- [x] Every server page uses the new look and shows the logo; desktop and phone screenshots before and after.
- [x] No language switch, no Arabic strings file, `<html lang="en">` on every page (tests).
- [x] The Telegram box is ticked on a new form, keeps the student's choice after a refused attempt, and shows the benefit, risk and link (tests).
- [x] The font, logo, stylesheet and script are served with the right type, `nosniff`, CSP and cache; unknown asset names are 404 (tests).
- [x] CSP, CSRF and the other page protections unchanged apart from `font-src 'self'` (tests).
- [x] D18, P13, P08, T115 and the design-system and security notes say the box is ticked by default.

## Implementation

- `web/login.py`: language handling removed; `FONT_FILE`, `_ASSETS` (adds `logo.svg`, the woff2) and `_ASSET_HEADERS`; the page head preloads the font and the header shows the logo; `_show` ticks `telegram_notify` on a new form when notifications are set up; `_telegram_box` renders the option card; the re-arm box uses the same card.
- `web/disconnect.py`: English only.
- `web/strings/en.json`: `telegram_notify_badge`, `telegram_notify_benefit`; language keys removed.
- Tests: `tests/unit/test_login_page.py`, `tests/unit/test_disconnect_page.py`; `tests/unit/test_language.py` removed.
- Website copy that says the box is unticked (sign-in, notifications, FAQ, privacy pages in `site/`) is updated separately.
