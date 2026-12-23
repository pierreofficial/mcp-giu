---
id: T131
title: Connector name and logo in AI apps
status: In Review
milestone: M8
related_prds: [P07, P12]
related_decisions: [D15]
depends_on: [T107]
pr: "https://github.com/pierreofficial/mcp-giu/pull/324"
issue: 319
---

# T131: Connector name and logo in AI apps

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P12](../prd/P12-public-website.md), [D15](../tdr/D15-azure-container-apps-hosting.md), [brand guidelines](../brand/brand-guidelines.md)  
**Engineering:** [design-system: name and icons in AI apps](../engineering/design-system.md#name-and-icons-in-ai-apps), [architecture: code layout](../engineering/architecture.md)  
**Depends on:** [T107](T107-server-links-to-website.md)

## What

When a student adds `https://connect.giu.unimcp.online/mcp` to an AI app, the app can show the name **GIU MCP** and our logo instead of `giu-cms` and a generic icon. The `initialize` answer carries the name, title, description, version, website and icons, the server serves the website's icon set at its root, and its pages link the icons.

## Why

The owner asked that the name and logo show correctly when a student adds the connector (2026-12-23). A recognisable name and logo help students trust that they are signing in to the right connector ([P07](../prd/P07-student-login-and-onboarding.md); [brand guidelines §7](../brand/brand-guidelines.md#7-connector-and-app-icons)).

## How

1. `server.py`: `SERVER_NAME` becomes `giu-mcp`, with `SERVER_TITLE` "GIU MCP", `SERVER_DESCRIPTION` (read-only, not affiliated) and the installed package version. `serverInfo.icons` (MCP 2025-11-25 `icons`, supported by the `mcp` 2.4.0 SDK) starts, in every mode, with `icon-128.png` inlined as a `data:image/png;base64` URI (about 3 KB; Claude's app icon guidance asks for an inline PNG of 64–128 px under 10 KB, and a client that doesn't fetch icon URLs or a local server still gets the logo). With `public_url` (hosted mode), it then lists `icon-192.png`, `icon-512.png` and `favicon.svg` at the root of `PUBLIC_URL`. `websiteUrl` is the website's home page, or `PUBLIC_URL` without `SITE_URL`.
2. `web/icons.py`: serve `favicon.ico`, `favicon.svg`, `apple-touch-icon.png`, `icon-128.png`, `icon-192.png`, `icon-512.png`, `maskable-512.png` and the web app manifest `site.webmanifest` at the root, without a token, cached for a day, with `nosniff` and `default-src 'none'`. The files are copies of `site/public/` (plus `icon-128.png`, `icon-512.png` resized), packaged in `web/assets/icons/` so the image holds them. `mcp-giu web` registers the routes.
3. The login, consent and disconnect pages link the icons and the manifest in their `<head>` (allowed by their `img-src 'self'` and `manifest-src 'self'`). The favicon link says `sizes="48x48"`, the size of `favicon.ico`.
4. OAuth metadata: RFC 8414 authorization server metadata and RFC 9728 protected resource metadata have no logo field, and a client's `logo_uri` (RFC 7591) describes the client, not the server, so nothing changes there; no app reads a server logo from them.

## Acceptance criteria

- [x] `initialize` returns name `giu-mcp`, title "GIU MCP", the package version, the website, the inline 128 px icon and the three absolute icon URLs; without `PUBLIC_URL`, the inline icon (`tests/unit/test_web.py`).
- [x] Each icon and the manifest answer 200 without a token, with its media type, a one-day cache and `nosniff`; an unknown icon is 404 (`tests/unit/test_web.py`).
- [x] The sign-in page links the icons and the manifest (`tests/unit/test_login_page.py`).
- [x] After deploy, `https://connect.giu.unimcp.online/favicon.ico` answers 200 (checked 2026-12-23, with `/icon-192.png`, `/icon-512.png`, `/favicon.svg` and `/apple-touch-icon.png`).

## Blockers

None for the server. The owner's next steps, for Claude's icon: the Google Search Console Domain verification `TXT` for `unimcp.online` is in place since 2026-12-23 (public DNS shows it at `@` next to the Static Web Apps token; in Bicep as `apexTxtValues` in `infra/production.bicepparam`, so Infra applies keep it, [infra/README.md "Website domain"](../../infra/README.md#website-domain)). Finish the verification in Search Console if it isn't yet, then request indexing of `https://unimcp.online/` (it answers `301` to `https://giu.unimcp.online/` since 2026-12-23, so also request `https://giu.unimcp.online/`; whether Google's favicon service follows that redirect for `unimcp.online` is not verified). On 2026-12-23 `https://www.google.com/s2/favicons?domain=unimcp.online&sz=64` still gave the globe (404). Once it shows the logo, remove and add the connector in Claude.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Claude takes a custom connector's icon from Google's favicon service for the domain's registrable name, `unimcp.online`, which had no web address before T108's bare-domain step. What gives it the logo? | Answered | [T108](T108-website-custom-domain.md), its bare-domain steps: the bare `unimcp.online` serves or redirects to the website, which has the same favicon. Google's favicon service answers from Google's index, not a live fetch, so it shows a globe until Google has crawled `https://unimcp.online/` (on 2026-12-23, with `https://unimcp.online/` and its favicon already answering 200, it still gave the globe, 404, for `unimcp.online`, `giu.unimcp.online` and `connect.giu.unimcp.online`); verifying the domain in Google Search Console and requesting indexing speeds that up. After that, a student who added the connector before has to remove and add it again. Per-app findings: [design system](../engineering/design-system.md#name-and-icons-in-ai-apps). |
| Q2 | Claude and ChatGPT show the name the student types, and the guides say `GIU`; VS Code, Cursor, Claude Code and Gemini CLI show the config key `giu`. Should the website say "GIU MCP"? | Open | Website copy; out of this task. |
