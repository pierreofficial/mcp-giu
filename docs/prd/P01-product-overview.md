---
id: P01
title: Product overview
status: Approved
last_updated: 2026-12-21
related_tdrs: [D01, D02, D03, D04, D08, D11]
---

# P01: Product overview

## Problem

GIU course material lives in the CMS (`https://cms.giu-uni.de`): weekly lecture slides, lab manuals, assignments, a free-form announcements block on every course page, a cross-course notification feed and a group chat per course. To ask an AI assistant about any of it today, a student has to open the CMS, find the right course and week, download the PDF, and upload it into the chat. This is slow, works badly on a phone, and the assistant never sees the whole picture. It can't notice that the quiz in one course moved to the same day as a lab deadline in another.

The CMS has no API, so no assistant can reach it directly.

## Vision

**Any GIU student adds one URL to their AI assistant, logs in once, and the assistant can read their CMS for them.** It covers every course and season, each course's weekly content and announcements, the files themselves, and the cross-course notification feed. The assistant answers questions and connects information across courses. It works on the phone, the web and the desktop, and the student installs nothing.

## Audience

| Audience | Use |
|---|---|
| **GIU students** (primary) | Use the hosted server from Claude web, mobile or desktop as a custom connector, or from any client that supports remote MCP with OAuth ([Supported apps](#supported-apps)) |
| **The developer** | Runs a local dev mode over stdio with their own account to build and test. Not a product audience |
| **The owner (admin)** | Imports their local archive folder (past exams and quizzes, notes, thesis and internship material) for all students and re-imports it each semester ([P09](P09-student-archive.md)) |

Production is the **hosted** server ([D02](../tdr/D02-hosted-remote-mcp-as-production.md)). Local mode is for development and testing only.

## Supported apps

Checked in M8 ([T072](../tasks/T072-client-compatibility-check.md), 2026-12-21). The website guides ([T071](../tasks/T071-student-guide.md)) are written from these tables. `<URL>` is the production MCP address (`https://<host>/mcp`).

**Source:** "Works" is the owner's own test (the owner tested these apps before T072 and confirmed it on 2026-12-21; production ran image `3043842` when this was recorded, before the read-only tool annotations of T109 ([#243](https://github.com/pierreofficial/mcp-giu/pull/243))). Plans, menu names and approval options come from each app's official docs on 2026-12-21 and were not observed step by step. Sign-in was also checked on the server: Dynamic Client Registration plus `/authorize` with each app's callback address reaches the GIU login page.

| App | Works | Plan needed | How to add the server |
|---|---|---|---|
| Claude web | Yes | Free (one custom connector), Pro, Max. On Team or Enterprise only an Owner can add custom connectors | claude.ai → **Customize** → **Connectors** → **+ Add** → **Add custom connector** → paste `<URL>` → **Continue** → name it **GIU MCP** → **Add** → **Connect** → GIU login page. In a chat: **+** → **Connectors** to turn it on |
| Claude desktop | Yes | As Claude web | Same menus as Claude web. A connector added on the web also shows up in the desktop app |
| Claude mobile | Yes (M8 check) | As Claude web | Add the connector once on claude.ai (web), from a computer or from the phone's browser (Chrome on the phone → claude.ai → **Settings** → **Connectors** → add custom connector; owner-confirmed 2026-12-21), then use it in the app: **+** → **Connectors**. Claude connects from Anthropic's cloud, so nothing is installed on the phone. Anthropic's docs call adding from the mobile app itself beta, so the phone's browser is the reliable phone-only route |
| ChatGPT desktop app (Windows, macOS) | Yes | **Free works** (owner-confirmed 2026-12-21). After the connector is added once in the desktop app, it also appears and works in ChatGPT web and mobile on the same account (owner-observed; OpenAI's docs don't describe this sync). One of two Free routes; the other is chatgpt.com (next row) | Install the ChatGPT desktop app and sign in → **Settings** → **MCP servers** → **Add server** → name `giu-mcp` (letters, digits, `-` and `_` only), type **Streamable HTTP**, URL `<URL>` → save → **Restart** → **Authenticate** next to `giu-mcp` → GIU login page. In the composer, `/mcp` lists connected servers. Menu names are from OpenAI's docs, not observed step by step |
| ChatGPT web and mobile | Yes | **Free works** (owner-confirmed 2026-12-21): the owner added the connector on chatgpt.com in the phone's browser (Chrome) with a Free account, and it then synced to the ChatGPT app. Adding it in the desktop app (previous row) also works on Free. OpenAI's docs still say adding on the web needs Business, Enterprise or Edu, or Plus/Pro with developer mode, and that it can't be added in the mobile app (web only), so the phone's browser is the reliable phone-only route | chatgpt.com (on a computer or in the phone's browser) → **Settings** → **Apps** → **Advanced settings** → turn on **Developer mode** → **Create** (newer layout: **Plugins** → **+** → **Add custom MCP server**) → name **GIU MCP**, paste `<URL>`, authentication **OAuth** → confirm the warning → GIU login page. In a chat: **+** → **Developer mode** → pick the app |
| VS Code | Yes | GitHub Copilot (the free plan is enough) | One-click install link, or Command Palette → **MCP: Add Server** → **HTTP** → paste `<URL>` → name `giu-mcp` → **Global** → start the server → **Allow** the sign-in → GIU login page. Use in Copilot Chat (Agent mode) |
| Cursor | Yes | Hobby (free) or any paid plan | One-click install link, or **Cursor Settings** → **Tools & MCP** → **New MCP Server** (adds `"giu-mcp": {"url": "<URL>"}` to `mcp.json`) → **Connect** → GIU login page |
| Claude Code | Yes | Pro, Max, or an API (Console) account | `claude mcp add --transport http giu-mcp <URL>` → start `claude` → `/mcp` → `giu-mcp` → **Authenticate** → GIU login page |
| Gemini app (web and mobile) | Yes (owner-confirmed 2026-12-21, from Egypt) | Free. From Google's docs: personal Google account (not a school account), age 18+, English, Gemini Apps History on. Google's docs also say US only, but the owner did not hit that restriction from Egypt | gemini.google.com (computer) → **Settings** → **Connected Apps** → under **Custom apps**, **Add a custom app** → paste `<URL>` → **Next** → GIU login page. After adding it once on the web, it also works in the Gemini mobile app (owner-confirmed). In a chat, type `@` and pick the app. Menu names are from Google's docs, not observed step by step |
| Gemini CLI | Yes | Free with a personal Google account | `npm install -g @google/gemini-cli` → `gemini mcp add --scope user --transport http giu-mcp <URL>` → start `gemini` → `/mcp auth giu-mcp` → GIU login page → `/mcp list` shows the tools. Gemini Code Assist agent mode in VS Code reads the same `~/.gemini/settings.json` |

| App | Approvals ("Always allow") | Sign-in notes |
|---|---|---|
| Claude web, desktop, mobile | The approval prompt offers **Allow once** and **Always allow**. Per-tool permissions are also in the connector's settings. After T109, Claude groups the tools under read-only tools | OAuth with Dynamic Client Registration from Anthropic's cloud. The login page shows `claude.ai` as the app being connected |
| ChatGPT desktop app | Per-server approval mode (`default_tools_approval_mode` in `~/.codex/config.toml`: `auto`, `prompt`, `writes` or `approve`); `writes` asks only for tools not marked read-only (from docs, not observed) | Browser sign-in through a local loopback callback (`127.0.0.1`). The desktop app shares its MCP settings with the Codex CLI and IDE extension |
| ChatGPT web and mobile | Tools without `readOnlyHint` count as write actions and ask for confirmation each time. After T109 the read tools should run without asking | OAuth with Dynamic Client Registration from OpenAI's cloud (`chatgpt.com` callback) |
| VS Code | The **Allow** button has **Allow in this Session**, **Allow in this Workspace** and **Always Allow** | Browser sign-in through a local callback (`127.0.0.1`) or `vscode.dev/redirect` |
| Cursor | Approvals are set in **Cursor Settings** → **Agents** (auto-run, allowlist of MCP tools) | Browser sign-in, callback `cursor://anysphere.cursor-mcp/oauth/callback` |
| Claude Code | **Yes, and don't ask again** remembers a tool; `"permissions": {"allow": ["mcp__giu-mcp__*"]}` in settings allows all of them | Browser sign-in through a local callback (`localhost`) |
| Gemini app | Gemini asks for confirmation only for write actions | OAuth with Dynamic Client Registration from Google's cloud (`oauth-redirect.googleusercontent.com`) |
| Gemini CLI | The confirmation prompt has "always allow" options; `"trust": true` on the server in `settings.json` skips every confirmation | Browser sign-in through a local callback (`http://localhost:<port>/oauth/callback`). Our server doesn't advertise the RFC 9207 `iss` parameter, which the CLI accepts |

**Add once, use on the phone:** for Claude, ChatGPT and Gemini, add the server once from the web app (on a computer or in the phone's browser) or from the ChatGPT desktop app. It is then available in the same account's mobile app, and nothing is installed on the phone (owner-confirmed 2026-12-21). **No computer is needed:** the owner added it on claude.ai and on chatgpt.com (Free) in Chrome on the phone, and both connectors then appeared in the native apps (owner-confirmed 2026-12-21). The official docs call adding from the mobile apps beta (Claude) or not supported (ChatGPT, web only), so the phone's browser is the reliable phone-only route. For Gemini, adding it in the phone's browser was not tested.

**Get Started guides ([T071](../tasks/T071-student-guide.md)):** lead with the rule above, and give each app's page a phone-only flow (the phone's browser) next to the computer flow. Free ChatGPT users can add it on chatgpt.com or in the ChatGPT desktop app, then use it in ChatGPT anywhere (web, mobile, desktop). Neither Claude nor ChatGPT has an official link that opens the custom-connector form with the address filled in. Claude has an unofficial one (`claude.ai/customize/connectors?modal=add-custom-connector&connectorName=…&connectorUrl=…`, from a third-party article and Claude's own app-link file, not Anthropic's docs), which the Claude guide's phone flow uses as a best-effort shortcut with the manual steps beside it; ChatGPT has none. A tapped chatgpt.com, claude.ai or gemini.google.com link can open the phone app, where the connector can't be added, so the phone flow's main action copies the settings link to paste into the browser's address bar, next to links that ask the phone to stay in the browser ([T129](../tasks/T129-phone-settings-links.md)).

**Re-check after T109 is deployed** (T109 is merged; at the time of writing its deploy was still waiting for approval): the approval column for Claude (read-only grouping and **Always allow** for the whole group), ChatGPT web, mobile and desktop (read tools without confirmation), Gemini app (no confirmation for read tools) and, if they use `readOnlyHint`, VS Code and Cursor.

## Goals

1. **Zero-install access.** A student connects from the Claude mobile app as easily as from the desktop.
2. **Complete read coverage** of what a student sees in the CMS: courses (current and previous seasons), weeks and items, announcements, notifications, group chat and file contents.
3. **Answers instead of downloads.** The assistant reads PDF, PowerPoint, Word, Excel and ZIP files as text, and can look at a single page or slide as an image when a diagram matters.
4. **Cross-course awareness.** One call shows what's new across all courses, linked to the week and file it belongs to, including announcement changes such as "quiz moved from Sunday to Tuesday".
5. **Safe by design.** Read-only toward the CMS, each student sees only their own data, the plain password is never stored, and the student can disconnect and delete at any time.

## Non-goals

- **Writing to the CMS.** No posting in chat, rating, submitting, marking content as seen, or "Report an Issue".
- **An official university service.** This is an independent student project. University IT is not contacted (accepted risk, see [operations](../engineering/operations.md#known-risks)).
- **A separate app or website for browsing the CMS.** The only UI is the login, consent and disconnect pages, plus a public informational website (guides, privacy, [P12](P12-public-website.md)) that never shows CMS content. The AI client is the interface.
- **Video transcription.** Videos are files under `/Uploads/` on the CMS (MP4, MKV or WMV); they are returned as links only and never downloaded.
- **Background monitoring or push alerts.** The server contacts the CMS only while serving a student's request ([D10](../tdr/D10-on-demand-announcement-tracking.md)). Exception: opt-in Telegram notifications ([P13](P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)).
- **Supporting other universities or CMSs.**

## Capabilities (one PRD each)

| PRD | Capability | Tools |
|---|---|---|
| [P02](P02-courses-and-content.md) | Courses, weeks and items, previous seasons | `list_courses`, `get_course` |
| [P03](P03-announcements-notifications.md) | Course announcements with change tracking, notification feed, cross-course overview | `get_announcements`, `get_notifications`, `get_notification`, `overview` |
| [P04](P04-file-reading.md) | Reading files as text and pages as images | `read_file`, `view_page` |
| [P05](P05-search-and-sync.md) | Full-text search and pre-fetching | `search`, `sync` |
| [P06](P06-group-chat.md) | Read-only course group chat | `get_group_chat` |
| [P07](P07-student-login-and-onboarding.md) | Adding the connector, login, disconnect, password change | (OAuth flow) |
| [P08](P08-privacy-and-trust.md) | What is stored, privacy page, risk disclosure | (pages and policy) |
| [P09](P09-student-archive.md) | Shared student archive (past exams and quizzes) imported by the owner, CMS preferred (M9) | `search_archive` |
| [P12](P12-public-website.md) | Public website: landing page, get-started guides, prompts, tools reference, privacy and terms (M13) | (static site) |
| [P13](P13-telegram-notifications.md) | Opt-in Telegram notifications for new CMS content, announcements, attendance warnings, exam seats and grades (no values), and password-expiry warnings (M14, proposed) | `telegram_link`, `get_notification_settings`, `set_notification_settings` |

## Example questions the product must handle

- "What's due this week across all my courses?"
- "Did anything change in the CSEN 401 announcements since I last checked?"
- "Summarise the Week 2026-11-30 lecture in Computer Networks and explain the diagram on slide 14."
- "When are the TA office hours for Digital Logic?"
- "Which lecture covered pipelining? Find it across this season and last season."
- "What were people saying in the group chat about the project deadline?"

## Success metrics

| Metric | Target | How measured |
|---|---|---|
| Works end-to-end from the Claude mobile app | Yes, before launch | M8 manual check |
| Beta students who complete login on the first try | Most of the beta group | Login success vs. failure counts (no personal data) |
| Tool call success rate (no server or parser error) | ≥ 99 % over a week | Request metrics |
| Median `get_course` latency with a warm CMS session | A few seconds or less | Request metrics |
| Parser breakage detected before a student reports it | Always | Parser-check alerts ([operations](../engineering/operations.md)) |
| Accidental write requests sent to the CMS | Zero, ever | Allow-list tests and blocked-request counter |
| AD account lockouts caused by the server | Zero | No-retry-on-401 tests; support reports |
| Monthly running cost at launch | Roughly 5–20 USD at first; the Azure estimate is about 55–80 USD per environment ([D15](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)) | Azure bill |

Exact numeric targets for latency and login success are set during the beta.

## Acceptance criteria

- [x] A student can add the server URL as a custom connector in Claude (web, mobile, desktop), log in once and use every tool in P02–P06. (Owner-confirmed in M8, [T072](../tasks/T072-client-compatibility-check.md).)
- [ ] Every request the server sends to the CMS is on the read-only allow-list.
- [ ] Two students using the server at the same time never see each other's data.
- [ ] The privacy and risk page is live before the first beta student connects.

## Open questions

| Question | Owner / when to decide |
|---|---|
| Hosting provider (Europe) | Decided: Azure Container Apps ([D15](../tdr/D15-azure-container-apps-hosting.md)) |
| Domain name | Before M8 |
| Which students form the beta group | Before M8 |
| Whether VS Code and Cursor work as clients | Decided: both work, as do ChatGPT, Claude Code and Gemini ([Supported apps](#supported-apps), [T072](../tasks/T072-client-compatibility-check.md)) |

## Related

- TDRs: [D01](../tdr/D01-http-scraping-with-ntlm.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D11](../tdr/D11-hosting-region-and-provider.md)
- Engineering: [architecture](../engineering/architecture.md), [roadmap](../engineering/roadmap.md)
