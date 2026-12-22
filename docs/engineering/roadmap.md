# Roadmap

Delivery milestones from the plan. Each one ships through one or more PRs to `main`. Status is updated as milestones complete.

| # | Milestone | Status |
|---|---|---|
| ✅ | Feasibility | Done 2026-12-19 |
| — | Project docs and agent skills | Done 2026-12-19 |
| M1 | Skeleton and multi-user core | Done 2026-12-20 |
| M2 | Courses, announcements, notifications | Done 2026-12-20 |
| M3 | Group chat | Done 2026-12-20 |
| M4 | File reading | Done 2026-12-20 |
| M5 | Storage, search, change tracking | Done 2026-12-20 |
| M6 | Hosted mode and login | Done 2026-12-20 |
| M7 | Production hardening | In progress (5 of 7 tasks done) |
| M8 | Production launch | In progress (1 of 6 tasks done) |
| M9 | Student archive | Done 2026-12-20 |
| M10 | File reading quality | Not started (measure first: T083 and T102, then the baseline report) |
| M11 | Student portal | Done 2026-12-21 |
| M12 | Student portal details | Done 2026-12-21 (live checks still open in T097, T099 and T100) |
| M13 | Public website | Not started (planned 2026-12-21) |
| M14 | Telegram notifications | Planned (D18 accepted 2026-12-22 after the security review T111) |

```mermaid
flowchart LR
    F[Feasibility ✅] --> M1[M1 Core]
    M1 --> M2[M2 Courses]
    M2 --> M3[M3 Chat]
    M3 --> M4[M4 Files]
    M4 --> M5[M5 Storage & search]
    M5 --> M6[M6 Hosted + login]
    M6 --> M7[M7 Hardening]
    M7 --> M8[M8 Launch]
    M5 --> M9[M9 Student archive]
    M6 --> M11[M11 Student portal]
    M11 --> M12[M12 Portal details]
    M5 --> M10[M10 File reading quality]
    M6 --> M13[M13 Website]
    M13 --> M8
    M12 --> M14[M14 Notifications]
```

## Feasibility (done 2026-12-19)

- Cloud IPs from AWS, Google, Azure, Hetzner and DigitalOcean reach the CMS.
- NTLM login with the NT hash alone works.
- 10 repeated logins from one IP were not throttled.
- A fresh login takes about 2.3 s; Europe is about 300 ms from the CMS (Amsterdam, Germany, Finland).

See [D01](../tdr/D01-http-scraping-with-ntlm.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D11](../tdr/D11-hosting-region-and-provider.md).

## M1: Skeleton and multi-user core

**Scope:** repo skeleton, Docker image, `docker compose` (app + Postgres), CI. Multi-user core: `UserContext`, per-user CMS session pool, allow-list, rate limiter, no-retry-on-401. Dev mode over stdio with env-var credentials. `list_courses`.

**Done when:**
- `list_courses` returns the live courses in dev mode.
- A wrong password gives one 401 and a clear message.
- CI is green.

Also fill in [dev-setup](dev-setup.md) with the real commands. PRDs: [P02](../prd/P02-courses-and-content.md), [P07](../prd/P07-student-login-and-onboarding.md) (dev mode).

## M2: Courses, announcements, notifications

**Scope:** course page parser (announcements → Markdown), `get_course`, `get_announcements`, notifications tools (`get_notifications`, `get_notification`), previous seasons.

**Done when:**
- All current and previous-season courses parse.
- The office-hours table comes out as a Markdown table.

PRDs: [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md).

## M3: Group chat

**Scope:** inspect the `GetallPosts` response, parser, `get_group_chat`. Fill in the chat details in [cms-reference](cms-reference.md#open-items).

**Done when:**
- Recent messages are returned.
- No blocked request is ever sent.

PRD: [P06](../prd/P06-group-chat.md).

## M4: File reading

**Scope:** worker + job table; download, text extraction, OCR, ZIP inner files, LibreOffice and PyMuPDF rendering; `read_file`, `view_page`.

**Done when:**
- PDF, scanned PDF, PPTX, DOCX, XLSX and ZIP return text.
- A PDF page and a PPTX slide return images, inside the Docker image.

Note: downloads are done by `web`, not the worker ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). PRD: [P04](../prd/P04-file-reading.md).

## M5: Storage, search, change tracking

**Scope:** Postgres cache (per-user + shared file cache with access rule), full-text search, announcement change tracking, `sync`, `search`, `overview` with linking.

**Done when:**
- A phrase inside a lecture PDF is found.
- An edited announcement fixture shows a diff.
- Isolation tests pass.

PRDs: [P03](../prd/P03-announcements-notifications.md), [P05](../prd/P05-search-and-sync.md).

## M6: Hosted mode and login

**Scope:** Streamable HTTP, OAuth 2.1 (PKCE, dynamic client registration), login page with attempt limits, NT-hash vault with per-connection key in the token, disconnect/delete.

**Done when:**
- Two test accounts work side by side and can't see each other's data.
- Reconnect after a simulated password change works.
- Repeated wrong passwords are blocked before reaching the CMS.

The M6 open points in [P07](../prd/P07-student-login-and-onboarding.md#open-questions) and [D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points) were decided on 2026-12-19 (attempt limits, token lifetime, shared session, 401 handling, disconnect all devices). The token format inside the SDK stays open.

## M7: Production hardening

**Scope:** global CMS cap, kill switch, structured logs without secrets, metrics and alerts, health check, backups, deployment on Azure (production directly, no separate staging; owner, 2026-12-21).

**Done when:**
- Production runs the full flow from Claude web, with only the owner's account.

Hosting decided: Azure Container Apps in Switzerland North ([D15](../tdr/D15-azure-container-apps-hosting.md)); global cap 5 requests per second ([T059](../tasks/T059-global-cms-cap.md)). The deployment needs the owner's Azure subscription; the test account is the owner's own CMS account ([T064](../tasks/T064-staging-deployment.md)). See [operations](operations.md).

## M8: Production launch

**Scope:** security review, then make the repo public; domain + HTTPS, with the server on `connect.giu.unimcp.online` ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)); production launch (the deployment itself is built in M7, [T064](../tasks/T064-staging-deployment.md)); check Claude, ChatGPT, VS Code, Cursor and Claude Code. The student guide and the privacy and risk page moved to the public website in M13 on 2026-12-21; the beta launch waits for M13.

**Done when:**
- It works end to end from the **Claude mobile app**.
- A small beta group of students uses it first, then it opens to all.

Needs the domain ([T068](../tasks/T068-domain-and-https.md)) and beta group decisions. The security review is done by an AI security-review agent ([T066](../tasks/T066-security-review.md)). Follow the [launch checklist](operations.md#launch-checklist).

## M9: Student archive

**Scope:** admin-only import of the owner's local folder (past exams and quizzes, semester content, lecture notes, thesis and internship material) into the hosted server, processed once through the shared extraction, OCR and search pipeline; incremental re-import each semester; mapping to CMS courses; hiding duplicates of CMS files; `search_archive` with the "student archive, may be outdated" label; reading archive files after a hit. Tasks [T075](../tasks/T075-archive-storage.md) to [T082](../tasks/T082-archive-file-reading.md).

**Done when:**
- A synthetic test folder is imported and its past-exam text is found with `search_archive`, every hit labelled with its year or semester.
- A re-import processes only new or changed files.
- An archive copy of a CMS file is hidden.

Can start any time after M5. The owner answered its open points on 2026-12-19 ([P09](../prd/P09-student-archive.md#decided-2026-12-19)). PRD: [P09](../prd/P09-student-archive.md). Decision: [D13](../tdr/D13-student-archive-import.md).

## M10: File reading quality

**Scope:** read every course file (lectures, labs, tutorials, assignments, sheets, exams; PDF, PowerPoint, Word, Excel, ZIP, text and code, images) with fewer tokens and no lost content, keep the worker responsive under load, and answer completely at a fitting length:

- a reading benchmark with a lossless coverage test, and a concurrency load test against a fake CMS;
- a baseline report to the owner before any optimisation;
- worker job priority, OCR in small batches and partial reads that list pages still waiting for OCR;
- compact, lossless page text with a rule per file type;
- token-budgeted `read_file` chunks with a progress footer and an actionable `still_processing`;
- an `outline` tool for a course and a file, and a search notice when course files aren't read yet;
- MCP study prompts for any material with a completeness rule, and the same reading guidance in the server instructions and tool descriptions.

Tasks [T083](../tasks/T083-reading-benchmark.md) to [T087](../tasks/T087-mcp-prompts.md), [T101](../tasks/T101-worker-priority-chunked-ocr.md) and [T102](../tasks/T102-concurrency-load-test.md).

**Order** ([D14](../tdr/D14-compact-complete-file-reading.md) decision 1, [tasks README](../tasks/README.md#m10-order)):

1. T083 and T102 (measurement).
2. The baseline report on current `main`, sent to the owner.
3. T101 (independent), and the PR stack T084 → T085 → T086 → T087, each PR with before/after tables.
4. The final summary of the full baseline against the end result, in T087's PR.

**Done when:**

- Reading the benchmark's slide fixtures fully takes at least 40% fewer tokens than the baseline, no other type takes more, and coverage is 100% for every file type.
- In the load test, an extract job never waits behind more than one OCR batch, and a file with OCR pending returns its readable pages at once.
- Every optimisation PR shows before/after tables, the recorded results are up to date, and the final summary went to the owner.
- In the [real-world reading check](testing.md#real-world-reading-check), a full-course summary has one section per file, every file is read to its last page, and the coverage line matches the course.

It works the same on a local or the production server: compaction happens at read time, so files already in the production cache need no re-extraction ([D14](../tdr/D14-compact-complete-file-reading.md) decision 4). Server-side LLM summaries were rejected (they drop information). Scaling the worker out is only a plan ([D14](../tdr/D14-compact-complete-file-reading.md#worker-autoscale-plan)) and needs the owner's approval. PRD: [P10](../prd/P10-file-reading-quality.md). Decision: [D14](../tdr/D14-compact-complete-file-reading.md).

## M11: Student portal

**Scope:** read the student portal (`portal.giu-uni.de`) with the credentials already in the vault, **GET requests only**:

- a portal client with one reused session per student, the first-request bootstrap, a browser `User-Agent`, closed-service detection, and the CMS rate limits and kill switch;
- a deny-by-default portal allow-list with a hard deny list (pages that show credentials for another system, account and admission pages, the assessment hand-off, every button and upload);
- `get_my_schedule`, `get_attendance_warnings`, `get_exam_seats`, `get_pending_evaluations` and `get_portal_service_status`;
- a grade access setting the student chooses at sign-in, and `get_midterm_results` (the grades box is ticked by default with opt-out since [T109](../tasks/T109-tool-annotations-grades-default.md)).

Tasks [T088](../tasks/T088-portal-client.md) to [T095](../tasks/T095-get-portal-service-status.md).

**Done when:**

- Each tool answers its user story from synthetic fixtures, and the isolation suite covers every portal tool.
- Tests prove that no request outside the portal allow-list is sent and that every deny-list page is blocked.
- A student without grade access gets no grades, and no grade page is requested for them.
- The live smoke test reads the M11 pages with the owner's account (NT-hash login included) and stores nothing.
- The privacy page lists the portal data and the grades box.

Can start any time after M6 (vault and consent page); the tools also work in dev mode. Needs [D16](../tdr/D16-portal-access.md) accepted, and the NT-hash login on the portal confirmed first (confirmed on 2026-12-20, [T088](../tasks/T088-portal-client.md) Q5). Email is out of scope ([P11](../prd/P11-student-portal.md#non-goals)). PRD: [P11](../prd/P11-student-portal.md). Decision: [D16](../tdr/D16-portal-access.md).

## M12: Student portal details

**Scope:** the portal data that is only shown after choosing from a dropdown (a read-only "postback"): per-course grades, per-session attendance, the transcript and GPA, and previous-semester grades. Tasks [T096](../tasks/T096-portal-postback-rule.md) to [T100](../tasks/T100-get-previous-semester-grades.md).

**Done when:**

- Only the exact, reviewed dropdown selections can be sent, with no button or other field, and tests prove every other POST is blocked.
- Each tool answers its user story from synthetic fixtures built after one supervised layout check.

The owner accepted read-only postbacks on 2026-12-21 ([D16](../tdr/D16-portal-access.md#read-only-postbacks-accepted-option-c), decision 10: a strict per-page allow-list of exact dropdown postbacks); [T096](../tasks/T096-portal-postback-rule.md) builds the rule, the tools build on it. PRD: [P11](../prd/P11-student-portal.md).

## M13: Public website

**Scope:** a public, English-only website for GIU MCP, separate from the server, on the root of the product domain ([P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)):

- an Astro + Starlight site in `site/`, hosted on Azure Static Web Apps (Free), built and deployed by GitHub Actions with PR previews;
- a high-end landing page with one animated demo of a real tool flow, built with pinned design skills ([design-system: website](design-system.md#website));
- get-started guides for Claude, ChatGPT, VS Code, Cursor and Claude Code (the student guide, [T071](../tasks/T071-student-guide.md));
- example prompts, an FAQ, and a tools reference generated from the server's tool list;
- the privacy and terms pages ([T070](../tasks/T070-privacy-and-risk-page.md)), linked from the server's login, consent and disconnect pages;
- the custom domain: the site on `giu.unimcp.online` (the bare `unimcp.online` redirecting to it), with the server moving to `connect.giu.unimcp.online`.

Tasks [T103](../tasks/T103-website-scaffold-and-deploy.md) to [T108](../tasks/T108-website-custom-domain.md), with [T070](../tasks/T070-privacy-and-risk-page.md) and [T071](../tasks/T071-student-guide.md). Order: [tasks README](../tasks/README.md#m13-order).

**Done when:**

- The site is live on `giu.unimcp.online` with a valid certificate, and every page in P12 is published.
- A student who has never used connectors follows a guide to a working `list_courses` call.
- The tools page matches the server's tools, enforced by a test.
- The server's pages link to the website's privacy page, and `/privacy` redirects there.
- The site passes its review gate: WCAG 2.2 AA, the performance budget and `prefers-reduced-motion` ([design-system: website](design-system.md#website)).
- The site has everything an AI app directory asks for: a website, a privacy policy URL and a support contact.

Can start any time after M6; deploying needs the owner's Azure steps ([T103](../tasks/T103-website-scaffold-and-deploy.md)), and the custom domain needs [T068](../tasks/T068-domain-and-https.md). The beta launch ([T073](../tasks/T073-beta-launch.md)) waits for M13. PRD: [P12](../prd/P12-public-website.md). Decision: [D17](../tdr/D17-static-website-on-azure-static-web-apps.md).

## M14: Telegram notifications

**Scope:** opt-in Telegram notifications and password-expiry warnings ([P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)):

- a security review of D18 before any code ([T111](../tasks/T111-d18-security-review.md));
- the bot, the data model, the opt-in notifications key, and the link flow from the assistant and the sign-in page;
- a separate `notifier` Container App that checks the CMS notification feed, edited announcements, attendance warnings, exam seats, midterm results, the transcript and course grades on a schedule, within half of the global rate caps, with live requests first;
- the password-stopped message (level 1) and the expiry estimate with Telegram warnings and an AI reply note (level 2);
- the privacy page, website copy, monitoring and alerts.

Tasks [T111](../tasks/T111-d18-security-review.md) to [T126](../tasks/T126-notifications-monitoring-and-alerts.md). Phase 2, per-session attendance, is [T127](../tasks/T127-per-session-attendance-notifications.md). Order: [tasks README](../tasks/README.md#m14-order).

**Done when:**

- D18 is accepted after the security review, and every review finding is fixed or recorded.
- A student can link Telegram, gets one message per new item in each phase 1 category, and never sees a grade value in Telegram.
- The first 401 causes exactly one failed attempt and one message; a sign-in after it re-arms notifications and starts the expiry warnings.
- Under load, live tool calls keep at least half of each global cap, and the total stays at the cap.
- The privacy page lists every new stored item before the feature is offered.

Builds on M11 and M12 (the portal tools it reuses) and M6 (login). Can run in parallel with M8 and M13, but students are offered it only after the beta launch ([T073](../tasks/T073-beta-launch.md)). PRD: [P13](../prd/P13-telegram-notifications.md). Decision: [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md).
