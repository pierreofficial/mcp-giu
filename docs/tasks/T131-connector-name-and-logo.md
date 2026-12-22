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

1. `server.py`: `SERVER_NAME` becomes `giu-mcp`, with `SERVER_TITLE` "GIU MCP", `SERVER_DESCRIPTION` (read-only, not affiliated) and the installed package version. With `public_url` (hosted mode), `serverInfo.icons` lists `icon-192.png`, `icon-512.png` and `favicon.svg` at the root of `PUBLIC_URL` (MCP 2025-11-25 `icons`, supported by the `mcp` 2.4.0 SDK). `websiteUrl` is the website's home page, or `PUBLIC_URL` without `SITE_URL`.
2. `web/icons.py`: serve `favicon.ico`, `favicon.svg`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` and `maskable-512.png` at the root, without a token, cached for a day, with `nosniff` and `default-src 'none'`. The files are copies of `site/public/`, packaged in `web/assets/icons/` so the image holds them. `mcp-giu web` registers the routes.
3. The login, consent and disconnect pages link the icons in their `<head>` (allowed by their `img-src 'self'`).
4. OAuth metadata: the SDK's authorization server and protected resource metadata have no logo field, and a client's `logo_uri` comes from the client at registration, so nothing changes there.

## Acceptance criteria

- [x] `initialize` returns name `giu-mcp`, title "GIU MCP", the package version, the website and the three absolute icon URLs (`tests/unit/test_web.py`).
- [x] Each icon answers 200 without a token, with its media type, a one-day cache and `nosniff`; an unknown icon is 404 (`tests/unit/test_web.py`).
- [x] The sign-in page links the icons (`tests/unit/test_login_page.py`).
- [ ] After deploy, `https://connect.giu.unimcp.online/favicon.ico` answers 200.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Claude takes a custom connector's icon from Google's favicon service for the domain's registrable name, `unimcp.online`, which has no web address today. What gives it the logo? | Answered | [T108](T108-website-custom-domain.md), its bare-domain steps: the bare `unimcp.online` redirects to the website, which has the same favicon. After that, a student who added the connector before has to remove and add it again. |
| Q2 | Claude and ChatGPT show the name the student types, and the guides say `GIU`; VS Code, Cursor, Claude Code and Gemini CLI show the config key `giu`. Should the website say "GIU MCP"? | Open | Website copy; out of this task. |
