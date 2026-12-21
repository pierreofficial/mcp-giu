---
id: T071
title: Get-started guides on the website
status: Ready
milestone: M13
related_prds: [P07, P12]
related_decisions: [D02, D17]
depends_on: [T103, T104, T072]
pr: ""
issue: 72
---

# T071: Get-started guides on the website

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P12](../prd/P12-public-website.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [design-system: website](../engineering/design-system.md#website)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md), [T104](T104-landing-page-and-site-design.md), [T072](T072-client-compatibility-check.md)

## What

Write the student guides on the website's `/get-started/` section: how to add the server in each supported app, sign in, check it works, and disconnect.

- Claude: web, desktop and mobile (custom connector).
- ChatGPT (connector / developer mode, as available on the student's plan). Free ChatGPT users can add the server on chatgpt.com (on a computer or in the phone's browser) or in the ChatGPT desktop app, then use it in ChatGPT web, mobile and desktop ([P01 supported apps](../prd/P01-product-overview.md#supported-apps), owner-confirmed in T072).
- Gemini app: add the server once on gemini.google.com (Settings → Connected Apps → Add a custom app), then use it on the web and in the Gemini mobile app. It works from Egypt (owner-confirmed in T072); mention Google's personal-account and 18+ limits.
- Phone users: for Claude, ChatGPT and Gemini, the server is added once from the web app or the ChatGPT desktop app and is then available in the mobile app ([P01 supported apps](../prd/P01-product-overview.md#supported-apps)). No computer is needed: adding it on claude.ai and chatgpt.com in the phone's browser works, and the connector then appears in the native app (owner-confirmed in T072). Adding it in the native apps themselves is beta (Claude) or not supported (ChatGPT), so the phone guides use the browser. For Gemini, the phone-browser route is untested; check it before publishing that step.
- VS Code and Cursor, with one-click install buttons (deep links that add the server).
- Claude Code, with the one-line `claude mcp add` command and a copy button.
- Signing in: the login and consent page, the grade-access box, and what "Connect" does.
- Disconnecting: in the app, and "Disconnect all devices" on the server.

Moved to M13 on 2026-12-21: the owner decided that the student guide lives on the website (Q1).

## Why

- The plan lists a student guide ("add custom connector") for launch.
- [P12](../prd/P12-public-website.md) stories 2–5 and R3: a student who has never used connectors should get to a working answer without help.

## How

1. Use the results of [T072](T072-client-compatibility-check.md): which apps and plans work, and the exact menu names. Only apps that passed get a guide; the others are listed as "not supported yet" with the reason.
2. One page per app, with numbered steps and screenshots taken with the owner's account, course data made up or blurred (Q2). Every page shows the server address from the site's `SERVER_URL` constant, with a copy button, so the switch to `mcp.<domain>` ([T108](T108-website-custom-domain.md)) is one change.
3. Build the VS Code and Cursor install buttons from `SERVER_URL` (`vscode:mcp/install?...` and Cursor's install link) and test them on both apps.
4. Give the Claude, ChatGPT and Gemini pages a phone-only flow, next to the computer flow:
   - a one-tap **Copy** button for the server address;
   - a link that opens the app's connector settings in the browser, for example `https://claude.ai/customize/connectors`, and the ChatGPT and Gemini equivalents (test each link on a phone before publishing);
   - three or four numbered steps with phone screenshots;
   - a tip for when the link opens the native app instead of the browser: long-press the link → **Open in browser**, or turn on Chrome's **Desktop site**;
   - a note that after adding, the connector appears in the native app by itself.
   There is no official link that opens the Claude or ChatGPT custom-connector form with the address filled in, so the pages must not promise one-tap install for these apps.
5. End every guide with a first prompt that calls `list_courses`, and link the prompts page and the FAQ ([T106](T106-example-prompts-and-faq.md)).
6. Add a short "Sign in" page with a screenshot of the login and consent page, the grade-access box, and links to the privacy page ([T070](T070-privacy-and-risk-page.md)).
7. Add a "Disconnect" page: removing the connector in each app, and "Disconnect all devices" for a lost device ([P07](../prd/P07-student-login-and-onboarding.md) R11, R15).
8. Add alt text to every screenshot, and keep the images small (compressed, sized to their display width).

## Acceptance criteria

- [ ] A student who has never used connectors can follow the guide for their app to a working `list_courses` call (checked with one or two students in [T073](T073-beta-launch.md)).
- [ ] Every app that passed T072 has a guide; the VS Code and Cursor buttons install the server.
- [ ] The Claude, ChatGPT and Gemini pages each have a phone-only flow: (a) a one-tap Copy button for the server address; (b) a link that opens the app's connector settings in the browser (such as `https://claude.ai/customize/connectors`, or the ChatGPT equivalent); (c) three or four steps with screenshots; (d) a tip for when the link opens the native app instead of the browser (long-press → **Open in browser**, or Chrome **Desktop site**); (e) a note that after adding, the connector appears in the native app automatically. No page promises one-tap install for Claude or ChatGPT.
- [ ] The server address appears only through `SERVER_URL`.
- [ ] Screenshots show no real student data and have alt text.
- [ ] Sign-in and disconnect pages are published.

## Blockers

None. It starts once its dependencies are done: the client results from [T072](T072-client-compatibility-check.md) and the site design from [T104](T104-landing-page-and-site-design.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Where is the student guide published (a page on the server, the repository README, or elsewhere)? | Answered | On the public website, with the privacy page ([P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)). (owner, 2026-12-21) |
| Q2 | Screenshots need a real account. Whose account, and what may they show? Suggested: the owner's account for the apps' own screens, cropped to the steps, and answers only on made-up data (a mock in the site, like the landing demo) so no real course, name or grade appears. | Answered | The owner's account, with course data made up or blurred. (owner, 2026-12-21) |