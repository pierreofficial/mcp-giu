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
| M8 | Production launch | In progress (1 of 8 tasks done) |
| M9 | Student archive | Done 2026-12-20 |
| M11 | Student portal | Done 2026-12-21 |
| M12 | Student portal details | Done 2026-12-21 (live checks still open in T097, T099 and T100) |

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

Hosting decided: Azure Container Apps in Germany West Central ([D15](../tdr/D15-azure-container-apps-hosting.md)); global cap 5 requests per second ([T059](../tasks/T059-global-cms-cap.md)). The deployment needs the owner's Azure subscription; the test account is the owner's own CMS account ([T064](../tasks/T064-staging-deployment.md)). See [operations](operations.md).

## M8: Production launch

**Scope:** security review, then make the repo public; domain + HTTPS, production launch (the deployment itself is built in M7, [T064](../tasks/T064-staging-deployment.md)), student guide ("add custom connector"), privacy and risk page; check VS Code and Cursor.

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

## M11: Student portal

**Scope:** read the student portal (`portal.giu-uni.de`) with the credentials already in the vault, **GET requests only**:

- a portal client with one reused session per student, the first-request bootstrap, a browser `User-Agent`, closed-service detection, and the CMS rate limits and kill switch;
- a deny-by-default portal allow-list with a hard deny list (pages that show credentials for another system, account and admission pages, the assessment hand-off, every button and upload);
- `get_my_schedule`, `get_attendance_warnings`, `get_exam_seats`, `get_pending_evaluations` and `get_portal_service_status`;
- a grade access opt-in, off by default, and `get_midterm_results`.

Tasks [T088](../tasks/T088-portal-client.md) to [T095](../tasks/T095-get-portal-service-status.md).

**Done when:**

- Each tool answers its user story from synthetic fixtures, and the isolation suite covers every portal tool.
- Tests prove that no request outside the portal allow-list is sent and that every deny-list page is blocked.
- A student without grade access gets no grades, and no grade page is requested for them.
- The live smoke test reads the M11 pages with the owner's account (NT-hash login included) and stores nothing.
- The privacy page lists the portal data and the grade opt-in.

Can start any time after M6 (vault and consent page); the tools also work in dev mode. Needs [D16](../tdr/D16-portal-access.md) accepted, and the NT-hash login on the portal confirmed first (confirmed on 2026-12-20, [T088](../tasks/T088-portal-client.md) Q5). Email is out of scope ([P11](../prd/P11-student-portal.md#non-goals)). PRD: [P11](../prd/P11-student-portal.md). Decision: [D16](../tdr/D16-portal-access.md).

## M12: Student portal details

**Scope:** the portal data that is only shown after choosing from a dropdown (a read-only "postback"): per-course grades, per-session attendance, the transcript and GPA, and previous-semester grades. Tasks [T096](../tasks/T096-portal-postback-rule.md) to [T100](../tasks/T100-get-previous-semester-grades.md).

**Done when:**

- Only the exact, reviewed dropdown selections can be sent, with no button or other field, and tests prove every other POST is blocked.
- Each tool answers its user story from synthetic fixtures built after one supervised layout check.

The owner accepted read-only postbacks on 2026-12-21 ([D16](../tdr/D16-portal-access.md#read-only-postbacks-accepted-option-c), decision 10: a strict per-page allow-list of exact dropdown postbacks); [T096](../tasks/T096-portal-postback-rule.md) builds the rule, the tools build on it. PRD: [P11](../prd/P11-student-portal.md).
