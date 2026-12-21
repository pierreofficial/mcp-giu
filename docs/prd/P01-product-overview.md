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
| **GIU students** (primary) | Use the hosted server from Claude web, mobile or desktop as a custom connector, or from any client that supports remote MCP with OAuth |
| **The developer** | Runs a local dev mode over stdio with their own account to build and test. Not a product audience |
| **The owner (admin)** | Imports their local archive folder (past exams and quizzes, notes, thesis and internship material) for all students and re-imports it each semester ([P09](P09-student-archive.md)) |

Production is the **hosted** server ([D02](../tdr/D02-hosted-remote-mcp-as-production.md)). Local mode is for development and testing only.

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
- **Background monitoring or push alerts.** The server contacts the CMS only while serving a student's request ([D10](../tdr/D10-on-demand-announcement-tracking.md)).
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

- [ ] A student can add the server URL as a custom connector in Claude (web, mobile, desktop), log in once and use every tool in P02–P06.
- [ ] Every request the server sends to the CMS is on the read-only allow-list.
- [ ] Two students using the server at the same time never see each other's data.
- [ ] The privacy and risk page is live before the first beta student connects.

## Open questions

| Question | Owner / when to decide |
|---|---|
| Hosting provider (Europe) | Decided: Azure Container Apps ([D15](../tdr/D15-azure-container-apps-hosting.md)) |
| Domain name | Before M8 |
| Which students form the beta group | Before M8 |
| Whether VS Code and Cursor work as clients | Checked in M8 |

## Related

- TDRs: [D01](../tdr/D01-http-scraping-with-ntlm.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D11](../tdr/D11-hosting-region-and-provider.md)
- Engineering: [architecture](../engineering/architecture.md), [roadmap](../engineering/roadmap.md)
