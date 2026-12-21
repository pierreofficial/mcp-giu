---
id: D02
title: Hosted remote MCP as production
status: Accepted
date: 2026-12-19
related_prds: [P01, P07, P08]
---

# D02: Hosted remote MCP as production

## Context

The product is for all GIU students, and many of them would use it mostly from a phone. An MCP server can be delivered in two ways:

- **Local (stdio):** each student runs the server on their own computer and the AI client starts it. This needs Python or Docker on the student's machine, a config file edit, and the credentials on that machine. It doesn't work on mobile or in Claude web.
- **Remote (Streamable HTTP + OAuth 2.1):** one hosted server; the student adds its URL as a custom connector. Claude web, mobile and desktop support remote MCP servers with OAuth; VS Code and Cursor also support remote MCP with OAuth (confirmed in M8, [T072](../tasks/T072-client-compatibility-check.md)).

A hosted server needs the student's credentials on our server, which is the main risk this project takes. [D04](D04-nt-hash-vault-per-connection-key.md) addresses it.

Feasibility (2026-12-19) showed that cloud servers can reach the CMS and log in ([D11](D11-hosting-region-and-provider.md)).

## Decision

**Production is a hosted remote MCP server** (Streamable HTTP + OAuth 2.1) for all GIU students. **Local stdio mode exists only for development and testing**, for the developer, with one account from environment variables.

| Mode | Purpose | Who | Clients |
|---|---|---|---|
| Hosted (production) | The real product | All GIU students | Claude web, mobile and desktop (custom connector); ChatGPT, VS Code, Cursor, Claude Code, Gemini app and Gemini CLI ([P01 supported apps](../prd/P01-product-overview.md#supported-apps)) |
| Dev (local) | Development, debugging, live tests | The developer only | MCP Inspector or Claude Desktop over stdio |

Both modes run the **same core code**. Dev mode skips OAuth and builds the user context from environment variables.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Hosted remote MCP, local only for dev** | Works on phone and web; nothing to install; one place to fix parsers; shared file cache saves work | We hold (encrypted) credentials; hosting cost and operations; one IP serves all students | **Chosen** |
| B: Local stdio for students | No credentials on our server; no hosting | Doesn't work on mobile or Claude web; install and config per student; every student's machine scrapes separately; parser fixes need every student to update | Rejected |
| C: Both as products | Choice for privacy-minded students | Two products to support and document; the local one still has B's problems | Rejected. Local stays dev-only |

## Consequences

- **Positive:** One-URL onboarding on any device ([P07](../prd/P07-student-login-and-onboarding.md)). A single deployment to update when the CMS changes. Files are processed once for everyone ([D06](D06-shared-file-cache-access-rule.md)).
- **Negative / trade-offs:** We must run a secure multi-user service: OAuth, a credentials vault, isolation between students, login-page protection, monitoring and backups. All traffic comes from one IP, so the CMS could slow it down or block it (only 10 logins were tested). The university may notice the traffic (accepted risk; IT is not contacted).
- **Follow-up work:** OAuth and the vault (M6), production hardening (M7), launch with a beta group (M8).

## Evidence

- 2026-12-19: cloud IPs from AWS, Google, Azure, Hetzner and DigitalOcean reach the CMS; NT-hash login works; 10 repeated logins from one IP were not throttled; a fresh login takes about 2.3 s.
- 2026-12-21 ([T072](../tasks/T072-client-compatibility-check.md)): the owner confirmed the hosted server works end-to-end from Claude mobile, web and desktop, ChatGPT, VS Code, Cursor and Claude Code (production ran image `3043842` when this was recorded). Gemini (app and CLI) supports remote MCP with OAuth and Dynamic Client Registration; the Gemini app is limited by Google's docs to US personal accounts (the owner later used it from Egypt; see the follow-up entry below). Dynamic Client Registration plus `/authorize` with each app's callback address reached the GIU login page. Plans, steps and approval options per app are in [P01](../prd/P01-product-overview.md#supported-apps).
- 2026-12-21 ([T072](../tasks/T072-client-compatibility-check.md) follow-up): the owner added the server from the ChatGPT desktop app on a **Free** ChatGPT account; it worked there and then also appeared and worked in ChatGPT web and mobile. Free ChatGPT users therefore have a route: add it once in the desktop app. The owner also used the Gemini app from Egypt: added once on gemini.google.com, it worked there and in the Gemini mobile app, so Google's documented US-only limit did not block it. For Claude, ChatGPT and Gemini, adding the server once on the web or desktop makes it available on mobile.
- 2026-12-21 ([T072](../tasks/T072-client-compatibility-check.md) phone-browser follow-up): the owner added the server in Chrome on a phone, not in the native apps, on claude.ai (**Settings** → **Connectors** → add custom connector) and on chatgpt.com (Free account). Both worked, and both connectors then appeared in the native apps. A student with only a phone can therefore connect without a computer. The official docs call adding from the mobile apps beta (Claude) or web only (ChatGPT), so the phone's browser is the reliable phone-only route.

## Open points

- Domain ([T068](../tasks/T068-domain-and-https.md)). The hosting provider is decided: Azure ([D15](D15-azure-container-apps-hosting.md)).

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D03](D03-python-fastmcp-streamable-http.md), [D04](D04-nt-hash-vault-per-connection-key.md), [D11](D11-hosting-region-and-provider.md)
- Engineering: [architecture](../engineering/architecture.md), [operations](../engineering/operations.md)
