# Tasks

Tasks split the plan into focused pieces of work. Each task solves **one problem**, follows the scope in the [PRDs](../prd/) and [decision records](../tdr/), and is numbered `TXXX` in sequence. Milestones M1–M14 are described in the [roadmap](../engineering/roadmap.md).

Each task file has front matter (`id`, `title`, `status`, `milestone`, `related_prds`, `related_decisions`, `depends_on`, `pr`, `issue`) and these sections, in order: **What**, **Why**, **How**, **Acceptance criteria**, **Blockers**, **Open questions**. New tasks start from [`_template.md`](_template.md). Tasks contain no assumptions: anything the plan and docs don't decide is an open question, and every answer is recorded in the task's Open questions table.

## Statuses

| Status | Meaning |
|---|---|
| `Blocked` | Has an open question or an external blocker. Can't be implemented until they are closed ([plan-task](../../.github/skills/plan-task/SKILL.md) closes questions) |
| `Ready` | Fully specified, no open questions. Can start once every task in `depends_on` is `Done` |
| `In Progress` | Being implemented, reviewed or fixed |
| `In Review` | All acceptance criteria met and reviewed; the pull request is open |
| `Done` | The pull request is merged |

## Workflow skills

| Skill | Use it to |
|---|---|
| [create-task](../../.github/skills/create-task/SKILL.md) | Turn a new requirement into a task file |
| [plan-task](../../.github/skills/plan-task/SKILL.md) | Settle scope, rules and edge cases before implementing |
| [implement-task](../../.github/skills/implement-task/SKILL.md) | Implement a `Ready` task and verify its acceptance criteria |
| [review-task](../../.github/skills/review-task/SKILL.md) | Review the implementation and fix defects |
| [open-pr](../../.github/skills/open-pr/SKILL.md) | Open the task's pull request (closes its issue on merge) |
| [run-task](../../.github/skills/run-task/SKILL.md) | Run all of the above end to end |

## GitHub issues and project

Every task has one GitHub issue, titled `TXXX: <task title>`, and that issue is an item in the private [MCP GIU project](https://github.com/users/pierreofficial/projects/4) (owner `pierreofficial`, project number 4). The issue number is in the task's `issue:` front matter and in the Issue column below.

**Source of truth:**

| Where | Holds |
|---|---|
| Task file (`docs/tasks/TXXX-....md`) | The details: What, Why, How, acceptance criteria, blockers, open questions and answers. Always edit the task file first. |
| GitHub issue | The user story, a short summary, the acceptance checklist, the open questions or blockers, and the PR link (the PR closes the issue). |
| Project `Status` field | The status. It always matches the task's `status:` front matter. |

Labels: one `area:` label (`cms`, `tools`, `files`, `storage`, `auth`, `ops`, `docs`) and one `type:` label (`feature`, `infra`, `security`, `docs`). The milestone is the task's `milestone` (`M1: ...` to `M14: ...`). Dependencies in `depends_on` are native issue dependencies ("blocked by").

**Who sets the status:**

| Status | Set by |
|---|---|
| `Blocked` / `Ready` | [create-task](../../.github/skills/create-task/SKILL.md) and [plan-task](../../.github/skills/plan-task/SKILL.md) |
| `In Progress` | [implement-task](../../.github/skills/implement-task/SKILL.md) (and [review-task](../../.github/skills/review-task/SKILL.md) when it goes back to fixing) |
| `In Review` | [open-pr](../../.github/skills/open-pr/SKILL.md), after the PR exists |
| `Done` | The project's built-in workflows, automatically, when the PR merges (`Closes #N` closes the issue) |

The project also has the built-in workflows "Item added to project" and "Pull request linked to issue", which can change the status on their own. That's why every skill sets the status explicitly **after** adding an item or opening a PR, then reads it back.

### Commands

Use the @pierreofficial account for every `gh` call:

```powershell
$env:GH_HOST = "github.com"
$env:GH_TOKEN = $env:COPILOT_GH_ACCOUNT_github_2E_com_pierreofficial
```

Set the project status of a task's issue (`$issue` from the task's `issue:`, `$status` one of `Blocked`, `Ready`, `In Progress`, `In Review`, `Done`):

```powershell
$projectId = gh project view 4 --owner pierreofficial --format json --jq .id
$field     = gh project field-list 4 --owner pierreofficial --format json --jq '.fields[] | select(.name=="Status")' | ConvertFrom-Json
$optionId  = ($field.options | Where-Object name -eq $status).id
$itemId    = gh project item-list 4 --owner pierreofficial --limit 500 --format json --jq ".items[] | select(.content.number==$issue) | .id"
gh project item-edit --project-id $projectId --id $itemId --field-id $field.id --single-select-option-id $optionId
# Read it back:
gh project item-list 4 --owner pierreofficial --limit 500 --format json --jq ".items[] | select(.content.number==$issue) | .status"
```

Create the issue for a new task and add it to the project ([create-task](../../.github/skills/create-task/SKILL.md) writes the body):

```powershell
$url = gh issue create --repo pierreofficial/mcp-giu --title "TXXX: <task title>" --body-file $env:TEMP\issue-TXXX.md `
  --milestone "<Mx: milestone title>" --label "area:<area>" --label "type:<type>"
gh project item-add 4 --owner pierreofficial --url $url
```

Add a "blocked by" dependency (the new issue is blocked by the issue of each task in `depends_on`):

```powershell
function Get-IssueNodeId($n) {
  gh api graphql -f query='query($n:Int!){repository(owner:"pierreofficial",name:"mcp-giu"){issue(number:$n){id}}}' -F n=$n --jq .data.repository.issue.id
}
gh api graphql -f query='mutation($i:ID!,$b:ID!){addBlockedBy(input:{issueId:$i,blockingIssueId:$b}){issue{number}}}' `
  -f i=(Get-IssueNodeId <new issue>) -f b=(Get-IssueNodeId <blocking issue>)
```

If `addBlockedBy` fails, add a line `Blocked by #N` to the issue body instead.

## All tasks

One line per task. Keep this table in sync with each task's front matter.

| ID | Issue | Title | Status | Description |
|---|---|---|---|---|
| [T001](T001-project-skeleton.md) | [#2](https://github.com/pierreofficial/mcp-giu/issues/2) | Python project skeleton | Done | uv project with Python 3.12, the package layout and pytest. |
| [T002](T002-docker-image.md) | [#3](https://github.com/pierreofficial/mcp-giu/issues/3) | Docker image with LibreOffice | Done | One Docker image with the app and headless LibreOffice, used for both web and worker. |
| [T003](T003-docker-compose-dev.md) | [#4](https://github.com/pierreofficial/mcp-giu/issues/4) | docker compose for development | Done | docker compose with the app and Postgres for local development. |
| [T004](T004-database-access-and-migrations.md) | [#5](https://github.com/pierreofficial/mcp-giu/issues/5) | Database access and migrations | Done | Choose and wire the Postgres driver and migration tool; tables come in later tasks. |
| [T005](T005-ci-pipeline.md) | [#6](https://github.com/pierreofficial/mcp-giu/issues/6) | CI pipeline | Done | GitHub Actions running tests with a Postgres service container and building the image. |
| [T006](T006-config-and-secret-types.md) | [#7](https://github.com/pierreofficial/mcp-giu/issues/7) | Configuration and secret types | Done | Settings from environment variables, with secret values wrapped so they never print. |
| [T007](T007-cms-request-allow-list.md) | [#8](https://github.com/pierreofficial/mcp-giu/issues/8) | CMS request allow-list | Done | One deny-by-default gate that every outgoing CMS request must pass. |
| [T008](T008-cms-ntlm-client.md) | [#9](https://github.com/pierreofficial/mcp-giu/issues/9) | CMS HTTP client with NTLM | Done | requests + requests-ntlm client with NT-hash login, the allow-list (blocked requests logged and counted) and no retry on 401. |
| [T009](T009-user-context-session-pool.md) | [#10](https://github.com/pierreofficial/mcp-giu/issues/10) | UserContext and per-user session pool | Done | Per-call UserContext and one reused, re-authenticating CMS session per user. |
| [T010](T010-per-user-rate-limiter.md) | [#11](https://github.com/pierreofficial/mcp-giu/issues/11) | Per-user rate limiter toward the CMS | Done | Limit CMS requests per user so one student can't flood the CMS. |
| [T011](T011-stdio-dev-mode.md) | [#12](https://github.com/pierreofficial/mcp-giu/issues/12) | stdio dev mode | Done | Run the MCP server over stdio with one account from env vars, for development only. |
| [T012](T012-list-courses-current.md) | [#13](https://github.com/pierreofficial/mcp-giu/issues/13) | list_courses for the current season | Done | Course list parser and the list_courses tool for the current season. |
| [T013](T013-live-smoke-test.md) | [#14](https://github.com/pierreofficial/mcp-giu/issues/14) | Opt-in live smoke test | Done | Read-only smoke test against the real CMS, only when GIU_LIVE=1. |
| [T014](T014-error-page-detection.md) | [#15](https://github.com/pierreofficial/mcp-giu/issues/15) | CMS error-page detection | Done | Detect the HTTP 200 'does not exist' page and report not found. |
| [T015](T015-tool-output-helpers.md) | [#16](https://github.com/pierreofficial/mcp-giu/issues/16) | Tool output helpers | Done | Shared helpers for Markdown output, inline IDs, error codes and chunk footers. |
| [T016](T016-all-courses-previous-seasons.md) | [#17](https://github.com/pierreofficial/mcp-giu/issues/17) | Previous seasons in list_courses | Done | Parse the all-courses page and support season=all or a season ID. |
| [T017](T017-course-page-parser.md) | [#18](https://github.com/pierreofficial/mcp-giu/issues/18) | Course page parser: weeks and items | Done | Parse a course page into weeks and items with contentIds. |
| [T018](T018-announcements-to-markdown.md) | [#19](https://github.com/pierreofficial/mcp-giu/issues/19) | Announcements block to Markdown | Done | Convert a course's announcements block to Markdown as-is, keeping tables and links. |
| [T019](T019-course-argument-resolution.md) | [#20](https://github.com/pierreofficial/mcp-giu/issues/20) | Course argument resolution | Done | Resolve a course argument given as a code, partial name or ID. |
| [T020](T020-get-course-tool.md) | [#21](https://github.com/pierreofficial/mcp-giu/issues/21) | get_course tool | Done | Return a course's announcements, then weeks and items with contentIds. |
| [T021](T021-get-announcements-tool.md) | [#22](https://github.com/pierreofficial/mcp-giu/issues/22) | get_announcements tool | Done | Return every course's announcements in one call. |
| [T022](T022-notifications-feed.md) | [#23](https://github.com/pierreofficial/mcp-giu/issues/23) | Notifications feed and get_notifications | Done | Parse the notification feed and expose get_notifications with filters and chunking. |
| [T023](T023-notification-detail.md) | [#24](https://github.com/pierreofficial/mcp-giu/issues/24) | get_notification tool | Done | Return one notification's title, summary and details. |
| [T024](T024-chat-protocol-discovery.md) | [#25](https://github.com/pierreofficial/mcp-giu/issues/25) | Group chat protocol discovery | Done | Document the chat page path, PageMethod URLs and formats; build synthetic fixtures. |
| [T025](T025-chat-allow-list-entries.md) | [#26](https://github.com/pierreofficial/mcp-giu/issues/26) | Chat entries in the allow-list | Done | Allow exactly the two read-only chat POSTs (and the chat page path if needed). |
| [T026](T026-get-group-chat-tool.md) | [#27](https://github.com/pierreofficial/mcp-giu/issues/27) | get_group_chat tool | Done | Parse chat messages and expose get_group_chat, read-only. |
| [T027](T027-job-table-and-worker.md) | [#28](https://github.com/pierreofficial/mcp-giu/issues/28) | Job table and worker process | Done | jobs table and a worker loop that claims jobs with SKIP LOCKED and has no credentials. |
| [T028](T028-file-store-tables.md) | [#29](https://github.com/pierreofficial/mcp-giu/issues/29) | Shared file store tables and image volume | Done | files and file_pages tables plus the disk volume for downloads and images. |
| [T029](T029-file-download-in-web.md) | [#30](https://github.com/pierreofficial/mcp-giu/issues/30) | File download in the web process | Done | Web downloads /Uploads files with the student's session and queues an extract job. |
| [T030](T030-pdf-text-extraction.md) | [#31](https://github.com/pierreofficial/mcp-giu/issues/31) | PDF text extraction | Done | Extract PDF text per page with PyMuPDF and flag pages with images. |
| [T031](T031-pdf-ocr.md) | [#32](https://github.com/pierreofficial/mcp-giu/issues/32) | OCR for scanned PDF pages | Done | OCR scanned PDF pages with rapidocr in the worker. |
| [T032](T032-pptx-extraction.md) | [#33](https://github.com/pierreofficial/mcp-giu/issues/33) | PowerPoint text extraction | Done | Extract slide title, text boxes, tables and speaker notes per slide. |
| [T033](T033-docx-extraction.md) | [#34](https://github.com/pierreofficial/mcp-giu/issues/34) | Word text extraction | Done | Extract Word headings, paragraphs and tables in order. |
| [T034](T034-xlsx-extraction.md) | [#35](https://github.com/pierreofficial/mcp-giu/issues/35) | Excel extraction | Done | Extract each sheet as a Markdown table. |
| [T035](T035-plain-text-and-image-files.md) | [#36](https://github.com/pierreofficial/mcp-giu/issues/36) | Text, code and image files | Done | Return code, txt and csv as-is; keep PNG/JPG for view_page. |
| [T036](T036-zip-inner-files.md) | [#37](https://github.com/pierreofficial/mcp-giu/issues/37) | ZIP listing and inner files | Done | List ZIP contents and read each inner file by its own type. |
| [T037](T037-pdf-page-rendering.md) | [#38](https://github.com/pierreofficial/mcp-giu/issues/38) | PDF page rendering | Done | Render PDF pages to PNG with PyMuPDF for view_page. |
| [T038](T038-pptx-slide-rendering.md) | [#39](https://github.com/pierreofficial/mcp-giu/issues/39) | PowerPoint slide rendering | Done | Render slides via LibreOffice (PPTX to PDF once, then PyMuPDF), else embedded images. |
| [T039](T039-read-file-tool.md) | [#40](https://github.com/pierreofficial/mcp-giu/issues/40) | read_file tool | Done | Return extracted text with page/slide markers, chunked about 20 pages at a time. |
| [T040](T040-view-page-tool.md) | [#41](https://github.com/pierreofficial/mcp-giu/issues/41) | view_page tool | Done | Return one PDF page or PPTX slide as an image, or a Word page's pictures as separate images. |
| [T041](T041-per-user-cache.md) | [#42](https://github.com/pierreofficial/mcp-giu/issues/42) | Per-user cache with TTLs | Done | Postgres cache per user with the plan's TTLs and refresh: true. |
| [T042](T042-file-access-rule.md) | [#43](https://github.com/pierreofficial/mcp-giu/issues/43) | File access rule | Done | file_access table; shared file content only for students whose own course page shows the link. |
| [T043](T043-full-text-index.md) | [#44](https://github.com/pierreofficial/mcp-giu/issues/44) | Full-text index | Done | search_docs table and tsvector indexes for announcements, items, notifications and file text. |
| [T044](T044-search-tool.md) | [#45](https://github.com/pierreofficial/mcp-giu/issues/45) | search tool | Done | Ranked search across the student's announcements, items, notifications and visible files. |
| [T045](T045-announcement-change-tracking.md) | [#46](https://github.com/pierreofficial/mcp-giu/issues/46) | Announcement change tracking | Done | Store each announcements version seen per user and show dated diffs. |
| [T046](T046-notification-linking.md) | [#47](https://github.com/pierreofficial/mcp-giu/issues/47) | Link notifications to course items | Done | Match each notification to its course week/item/contentId. |
| [T047](T047-unseen-content-parser.md) | [#48](https://github.com/pierreofficial/mcp-giu/issues/48) | Home page unseen-content parser | Done | Discover and parse the home page's unseen content list, read-only. |
| [T048](T048-overview-tool.md) | [#49](https://github.com/pierreofficial/mcp-giu/issues/49) | overview tool | Done | What's new across all courses: linked notifications, unseen content, announcement changes, deadlines. |
| [T049](T049-sync-tool.md) | [#50](https://github.com/pierreofficial/mcp-giu/issues/50) | sync tool | Done | Pre-fetch courses and optionally file text so search covers everything; returns progress. |
| [T050](T050-isolation-test-suite.md) | [#51](https://github.com/pierreofficial/mcp-giu/issues/51) | Isolation test suite | Done | Two fake users; prove no tool returns the other user's data. |
| [T051](T051-streamable-http-server.md) | [#52](https://github.com/pierreofficial/mcp-giu/issues/52) | Streamable HTTP transport | Done | Serve the same MCP tools over Streamable HTTP at /mcp. |
| [T052](T052-oauth-authorization-server.md) | [#53](https://github.com/pierreofficial/mcp-giu/issues/53) | OAuth 2.1 authorization server | Done | Authorization code with PKCE, dynamic client registration, access and refresh tokens. |
| [T053](T053-login-page.md) | [#54](https://github.com/pierreofficial/mcp-giu/issues/54) | Login and consent page | Done | Login page that checks credentials with one NTLM request and explains the stored-hash risk. |
| [T054](T054-nt-hash-vault.md) | [#55](https://github.com/pierreofficial/mcp-giu/issues/55) | NT-hash vault with per-connection key | Done | Store only the NT hash, AES-256-GCM encrypted with a per-connection key carried in the token. |
| [T055](T055-login-attempt-limiter.md) | [#56](https://github.com/pierreofficial/mcp-giu/issues/56) | Login attempt limiter | Done | Limit failed attempts per username and per IP with an increasing delay. |
| [T056](T056-hosted-user-context.md) | [#57](https://github.com/pierreofficial/mcp-giu/issues/57) | Hosted UserContext and re-authentication | Done | Build UserContext from the token and vault; re-authenticate; first 401 invalidates. |
| [T057](T057-disconnect-and-delete.md) | [#58](https://github.com/pierreofficial/mcp-giu/issues/58) | Disconnect and data deletion | Done | Disconnect deletes the vault entry and revokes tokens; define full data deletion. |
| [T058](T058-vault-expiry-cleanup.md) | [#59](https://github.com/pierreofficial/mcp-giu/issues/59) | 90-day vault expiry | Done | Delete vault entries unused for 90 days. |
| [T059](T059-global-cms-cap.md) | [#60](https://github.com/pierreofficial/mcp-giu/issues/60) | Global CMS request cap | Done | Cap requests toward the CMS at 5 per second for the whole server ([D15](../tdr/D15-azure-container-apps-hosting.md)), and portal requests at 5 per second with a separate cap. |
| [T060](T060-kill-switch.md) | [#61](https://github.com/pierreofficial/mcp-giu/issues/61) | Kill switch | Done | One setting pauses all CMS traffic. |
| [T061](T061-structured-logging.md) | [#62](https://github.com/pierreofficial/mcp-giu/issues/62) | Structured logs without secrets | Done | Structured logs that never contain secrets, with a scrub test. |
| [T062](T062-metrics-and-alerts.md) | [#63](https://github.com/pierreofficial/mcp-giu/issues/63) | Metrics, error tracking and alerts | Done | Request metrics, error tracking, and alerts on CMS error/401 spikes, parser breakage and blocked requests. |
| [T063](T063-health-endpoint.md) | [#64](https://github.com/pierreofficial/mcp-giu/issues/64) | Health endpoint | Done | Health check endpoint for web, covering the database. |
| [T064](T064-staging-deployment.md) | [#65](https://github.com/pierreofficial/mcp-giu/issues/65) | Staging deployment on Azure Container Apps | Done | Closed as won't do: production directly, no separate staging (owner, 2026-12-21). The infra and deploy work shipped under production ([D15](../tdr/D15-azure-container-apps-hosting.md)). |
| [T065](T065-daily-backups.md) | [#66](https://github.com/pierreofficial/mcp-giu/issues/66) | Daily backups (Postgres and file store) | In Review | Postgres Flexible Server and Azure Files backups kept 7 days, with tested restores. |
| [T066](T066-security-review.md) | [#67](https://github.com/pierreofficial/mcp-giu/issues/67) | Security review before production | Done | AI security review of the code, git history and Azure infrastructure before production. Closed with the old identity's cleanup on 2026-12-23. |
| [T067](T067-make-repo-public.md) | [#68](https://github.com/pierreofficial/mcp-giu/issues/68) | Make the repository public | Done | Switch the repository to public after the security review passes. |
| [T068](T068-domain-and-https.md) | [#69](https://github.com/pierreofficial/mcp-giu/issues/69) | Domain and HTTPS | Done | Own domain with an ACA managed certificate for production. |
| [T069](T069-production-deployment.md) | [#70](https://github.com/pierreofficial/mcp-giu/issues/70) | Production deployment on Azure | In Review | Production runs on `connect.giu.unimcp.online`, deployed by SHA after the owner's approval; launch checklist checked on 2026-12-23. Left: kill switch and alert channel test, Azure app push (Infra run), the client flow on the new address, the beta group. |
| [T070](T070-privacy-and-risk-page.md) | [#71](https://github.com/pierreofficial/mcp-giu/issues/71) | Privacy, terms and risk pages on the website | Done | Privacy and terms pages on the public website, written with Egypt's PDPL 151/2020 and GDPR in mind; sets the support contact. |
| [T071](T071-student-guide.md) | [#72](https://github.com/pierreofficial/mcp-giu/issues/72) | Get-started guides on the website | In Review | Per-app guides on the website (Claude, ChatGPT, Gemini, VS Code, Cursor, Claude Code, Gemini CLI) with animated app illustrations, sign-in and disconnect. |
| [T072](T072-client-compatibility-check.md) | [#73](https://github.com/pierreofficial/mcp-giu/issues/73) | Client compatibility check | Done | Check Claude mobile end-to-end, plus Claude web and desktop, ChatGPT, VS Code, Cursor, Claude Code and Gemini, for the guides. |
| [T073](T073-beta-launch.md) | [#74](https://github.com/pierreofficial/mcp-giu/issues/74) | Beta launch | Blocked | A small beta group uses production before the public launch. |
| [T074](T074-embedded-image-ocr.md) | [#75](https://github.com/pierreofficial/mcp-giu/issues/75) | OCR for large embedded images | Done | OCR large images in PDF pages with text, PPTX slides and DOCX files so their text is readable and searchable. |
| [T075](T075-archive-storage.md) | [#76](https://github.com/pierreofficial/mcp-giu/issues/76) | Archive storage tables | Done | Storage for archive files, their metadata and their removal. |
| [T076](T076-archive-manifest.md) | [#77](https://github.com/pierreofficial/mcp-giu/issues/77) | Archive course mapping, kind and semester | Done | Map archive folders to CMS courses, kinds and years or semesters. |
| [T077](T077-archive-import.md) | [#78](https://github.com/pierreofficial/mcp-giu/issues/78) | Admin archive import | Done | Admin-only one-time import of the owner's archive folder. |
| [T078](T078-archive-incremental-reimport.md) | [#79](https://github.com/pierreofficial/mcp-giu/issues/79) | Incremental archive re-import | Done | Re-import each semester that processes only new or changed files. |
| [T079](T079-archive-processing.md) | [#80](https://github.com/pierreofficial/mcp-giu/issues/80) | Archive processing through the shared pipeline | Done | Run archive files through the shared extraction, OCR and search pipeline. |
| [T080](T080-archive-duplicate-hiding.md) | [#81](https://github.com/pierreofficial/mcp-giu/issues/81) | Hide archive files that duplicate CMS files | Done | Hide archive files that duplicate a CMS file. |
| [T081](T081-search-archive-tool.md) | [#82](https://github.com/pierreofficial/mcp-giu/issues/82) | search_archive tool | Done | search_archive tool with labelled hits that tells the AI to prefer the CMS. |
| [T082](T082-archive-file-reading.md) | [#83](https://github.com/pierreofficial/mcp-giu/issues/83) | Reading and viewing archive files | Done | Read or view an archive file after a search_archive hit. |
| [T083](T083-reading-benchmark.md) | [#179](https://github.com/pierreofficial/mcp-giu/issues/179) | Reading benchmark and coverage test | In Review | Measure tokens, calls, time and lossless coverage of reading every file type (lectures, labs, Word, Excel, ZIP); commit the baseline. |
| [T084](T084-compact-page-text.md) | [#180](https://github.com/pierreofficial/mcp-giu/issues/180) | Compact, lossless page text | In Review | Per-type compaction at read time (repeated headers, build steps, empty pages and cells), with 100% line coverage. |
| [T085](T085-token-budgeted-chunks.md) | [#181](https://github.com/pierreofficial/mcp-giu/issues/181) | Token-budgeted chunks and a clear progress footer | In Review | Chunk read_file by about 10,000 tokens with a "read N of M pages" footer and an actionable still_processing. |
| [T086](T086-outline-tool.md) | [#182](https://github.com/pierreofficial/mcp-giu/issues/182) | outline tool and incomplete-search notice | In Review | List every course file with its state and size, or a file's pages; search says when files aren't read yet. |
| [T087](T087-mcp-prompts.md) | [#183](https://github.com/pierreofficial/mcp-giu/issues/183) | MCP prompts and server reading guidance | In Review | Study prompts for any material (summarize_course, explain_file, …) with a completeness rule and coverage line. |
| [T088](T088-portal-client.md) | [#186](https://github.com/pierreofficial/mcp-giu/issues/186) | Portal client and session | Done | NTLM portal client with the vault credentials, GET / bootstrap, browser User-Agent, closed-service detection and shared limits. |
| [T089](T089-portal-allow-list.md) | [#187](https://github.com/pierreofficial/mcp-giu/issues/187) | Portal allow-list and deny list | Done | Deny-by-default GET-only portal gate with a hard deny list (credential pages, buttons, uploads, other hosts). |
| [T090](T090-get-my-schedule.md) | [#188](https://github.com/pierreofficial/mcp-giu/issues/188) | get_my_schedule tool | Done | The student's weekly timetable from the portal, or one day of it. |
| [T091](T091-get-attendance-warnings.md) | [#189](https://github.com/pierreofficial/mcp-giu/issues/189) | get_attendance_warnings tool | Done | Courses with an attendance warning and its level (3 = dropped). |
| [T092](T092-get-exam-seats.md) | [#190](https://github.com/pierreofficial/mcp-giu/issues/190) | get_exam_seats tool | Done | Exam day, date, time, hall and seat for each published exam. |
| [T093](T093-get-midterm-results.md) | [#191](https://github.com/pierreofficial/mcp-giu/issues/191) | Grade access opt-in and get_midterm_results tool | Done | Grades off by default, one guard for every grade tool, and midterm percentages per course. |
| [T094](T094-get-pending-evaluations.md) | [#192](https://github.com/pierreofficial/mcp-giu/issues/192) | get_pending_evaluations tool | Done | Staff and course evaluations still to do (they lock the transcript); never submits. |
| [T095](T095-get-portal-service-status.md) | [#193](https://github.com/pierreofficial/mcp-giu/issues/193) | get_portal_service_status tool | Done | Whether each seasonal portal service is open, with the portal's reason when closed. |
| [T096](T096-portal-postback-rule.md) | [#194](https://github.com/pierreofficial/mcp-giu/issues/194) | Read-only portal postback rule | Done | D16 allows it (option C): exact (page, dropdown) postbacks only, after a supervised layout check. |
| [T097](T097-get-course-grades.md) | [#195](https://github.com/pierreofficial/mcp-giu/issues/195) | get_course_grades tool | Done | Quiz and assignment grades for one course (grade access, postback). |
| [T098](T098-get-attendance-detail.md) | [#196](https://github.com/pierreofficial/mcp-giu/issues/196) | get_attendance_detail tool | Done | Per-session attendance for one course (postback). |
| [T099](T099-get-transcript.md) | [#197](https://github.com/pierreofficial/mcp-giu/issues/197) | get_transcript tool | Done | Transcript and GPA for one year, or the pending evaluations that lock it (grade access, postback). |
| [T100](T100-get-previous-semester-grades.md) | [#198](https://github.com/pierreofficial/mcp-giu/issues/198) | get_previous_semester_grades tool | Done | Grades from a past semester (grade access, two chained postbacks). |
| [T101](T101-worker-priority-chunked-ocr.md) | [#226](https://github.com/pierreofficial/mcp-giu/issues/226) | Worker job priority and chunked OCR | In Review | Claim extract before render before OCR, OCR in 5-page batches, and partial reads that list pages still waiting for OCR. |
| [T102](T102-concurrency-load-test.md) | [#225](https://github.com/pierreofficial/mcp-giu/issues/225) | Concurrency load test | In Review | Repeatable 20-student load test against a fake CMS: latency, queue wait, time to ready, CMS cap, CPU and memory. |
| [T103](T103-website-scaffold-and-deploy.md) | [#231](https://github.com/pierreofficial/mcp-giu/issues/231) | Website scaffold and deploy | In Review | Astro + Starlight site in `site/`, a Static Web App in Bicep, and a GitHub Actions build, preview and deploy ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md)). |
| [T104](T104-landing-page-and-site-design.md) | [#232](https://github.com/pierreofficial/mcp-giu/issues/232) | Landing page and site design | In Review | High-end landing page with one animated demo, the site's design tokens, header and footer, built with pinned design skills. |
| [T105](T105-generated-tools-reference.md) | [#233](https://github.com/pierreofficial/mcp-giu/issues/233) | Generated tools reference | In Review | Export the server's tools to JSON with a staleness test, and build the website's tools page from it. |
| [T106](T106-example-prompts-and-faq.md) | [#234](https://github.com/pierreofficial/mcp-giu/issues/234) | Example prompts and FAQ | In Review | Prompts gallery with copy buttons and an FAQ ("Always allow", still processing, sign-in, disconnect, grades). |
| [T107](T107-server-links-to-website.md) | [#235](https://github.com/pierreofficial/mcp-giu/issues/235) | Server links to the website | In Review | `SITE_URL` setting; login, consent and disconnect pages link the website; `/privacy` and `/` redirect to it. |
| [T108](T108-website-custom-domain.md) | [#236](https://github.com/pierreofficial/mcp-giu/issues/236) | Website custom domain | Done | The site on `giu.unimcp.online` with the bare domain redirecting to it, and the server address switched to `connect.giu.unimcp.online`. |
| [T109](T109-tool-annotations-grades-default.md) | [#242](https://github.com/pierreofficial/mcp-giu/issues/242) | Read-only tool annotations and grades box ticked by default | In Review | Every tool annotated read-only so apps can approve them once; the consent page's grades box is ticked by default, with opt-out. |
| [T110](T110-worker-crash-reclaim.md) | [#256](https://github.com/pierreofficial/mcp-giu/issues/256) | Worker crash reclaim | In Review | A heartbeat lease on running jobs; jobs of a crashed worker are queued again at startup and every minute, and fail with a clear error after 3 claims. |
| [T111](T111-d18-security-review.md) | [#267](https://github.com/pierreofficial/mcp-giu/issues/267) | D18 security review | Done | Security review of the opt-in notifications key and background checks before any code; the owner accepts or rejects D18. |
| [T112](T112-telegram-bot-setup.md) | [#268](https://github.com/pierreofficial/mcp-giu/issues/268) | Telegram bot setup | In Progress | The bot in BotFather, its token in Key Vault (notifier only), its username as a `web` setting. |
| [T113](T113-notifications-data-model.md) | [#269](https://github.com/pierreofficial/mcp-giu/issues/269) | Notifications data model and migrations | In Review | Tables for links, settings, the notifications copy, schedule, fingerprints, sent log and the shared rate budget; new `users` columns. |
| [T114](T114-notifications-key.md) | [#270](https://github.com/pierreofficial/mcp-giu/issues/270) | Notifications key: wrap and unwrap | In Review | `web` wraps the opt-in copy with the public Key Vault key; only the notifier can unwrap; every deletion path. |
| [T115](T115-telegram-link-flow.md) | [#271](https://github.com/pierreofficial/mcp-giu/issues/271) | Telegram link flow and notification settings | In Review | Link from the assistant or the sign-in page with a one-time code; categories, quiet hours, `/stop`, `/unlink`. |
| [T116](T116-shared-rate-budget.md) | [#272](https://github.com/pierreofficial/mcp-giu/issues/272) | Shared rate budget with live priority | In Review | One Postgres-backed budget per upstream for `web` and the notifier: 5 a second in total, background at most 2.5, live first. |
| [T117](T117-notifier-service-and-scheduler.md) | [#273](https://github.com/pierreofficial/mcp-giu/issues/273) | Notifier service and scheduler | In Review | `mcp-giu notifier`: due checks, fingerprints, baseline, dedup, summaries, quiet hours, Telegram send queue. |
| [T118](T118-cms-feed-notifications.md) | [#274](https://github.com/pierreofficial/mcp-giu/issues/274) | CMS new-content and announcement notifications | In Review | New rows in the CMS notification feed, every 15 minutes. |
| [T119](T119-announcement-change-notifications.md) | [#275](https://github.com/pierreofficial/mcp-giu/issues/275) | Announcement change notifications | In Review | On "Update: Announcement", fetch that course page and send what changed. |
| [T120](T120-attendance-and-exam-seat-notifications.md) | [#276](https://github.com/pierreofficial/mcp-giu/issues/276) | Attendance-warning and exam-seat notifications | In Review | New or higher attendance warnings and published or changed exam seats. |
| [T121](T121-grade-notifications.md) | [#277](https://github.com/pierreofficial/mcp-giu/issues/277) | Grade notifications: midterms, transcript, course grades | In Review | "Grade is out" messages without values, for students with grade access. |
| [T122](T122-password-stopped-alert.md) | [#278](https://github.com/pierreofficial/mcp-giu/issues/278) | Password stopped working alert (level 1) | In Review | The first 401 stops notifications, deletes the copy and sends one message. |
| [T123](T123-password-expiry-estimate.md) | [#279](https://github.com/pierreofficial/mcp-giu/issues/279) | Password expiry estimate, warnings and AI reply note (level 2) | In Review | Estimate the next expiry after a re-sign-in; Telegram warnings at 7, 3 and 1 days; a note in AI replies; re-arm. |
| [T124](T124-notifier-infrastructure.md) | [#280](https://github.com/pierreofficial/mcp-giu/issues/280) | Notifier infrastructure | In Review | `unimcp-notifier` Container App, its identity, `notifier-vault-key` and secrets with least permissions. |
| [T125](T125-notifications-privacy-and-website.md) | [#281](https://github.com/pierreofficial/mcp-giu/issues/281) | Notifications privacy page and website | Done | Privacy page rows and risk text, a website page and the sign-in page text. |
| [T126](T126-notifications-monitoring-and-alerts.md) | [#282](https://github.com/pierreofficial/mcp-giu/issues/282) | Notifications monitoring and alerts | In Review | Metrics, alerts on 401 and unwrap spikes, and the runbook. |
| [T127](T127-per-session-attendance-notifications.md) | [#283](https://github.com/pierreofficial/mcp-giu/issues/283) | Per-session attendance notifications (phase 2) | Blocked | Later: a message when a session is recorded as absent. |
| [T128](T128-ops-alerts-to-telegram.md) | [#305](https://github.com/pierreofficial/mcp-giu/issues/305) | Ops alerts to Telegram | Blocked | Every action group alert also reaches the owner on Telegram through a small relay; email stays the fallback. |
| [T129](T129-phone-settings-links.md) | [#316](https://github.com/pierreofficial/mcp-giu/issues/316) | Phone-friendly settings links in the guides | In Review | Copy-the-settings-link button, links that keep the phone in the browser, and Claude's pre-filled form in the phone guides. |
| [T130](T130-notifications-pages-match-the-bot.md) | [#318](https://github.com/pierreofficial/mcp-giu/issues/318) | Notifications pages match the real messages | In Review | The notifications pages show the real GIU Alerts messages, with an animated chat, icon cards and a ticked-by-default sign-in box. |
| [T131](T131-connector-name-and-logo.md) | [#319](https://github.com/pierreofficial/mcp-giu/issues/319) | Connector name and logo in AI apps | In Review | The MCP server introduces itself as "GIU MCP" with its icons, and serves the brand icons at its root. |
| [T132](T132-sign-in-page-redesign.md) | [#320](https://github.com/pierreofficial/mcp-giu/issues/320) | Sign-in page redesign | In Review | The server's pages get the website's look and logo, become English only, and the Telegram box is ticked by default. |
| [T133](T133-turn-notifications-pages-on.md) | [#322](https://github.com/pierreofficial/mcp-giu/issues/322) | Turn the notifications pages on | In Review | `NOTIFICATIONS_LIVE` is `true`: the website says Telegram notifications are available. Merged after the owner has checked the bot. |
| [T134](T134-connector-name-giu-mcp.md) | [#326](https://github.com/pierreofficial/mcp-giu/issues/326) | Connector name GIU MCP in the guides | In Review | Students name the connector "GIU MCP" in the chat apps, and `giu-mcp` is the key in config files and commands. |
| [T135](T135-launch-qa.md) | [#333](https://github.com/pierreofficial/mcp-giu/issues/333) | Website launch QA fixes | Done | Before the public launch: no page is wider than a phone screen, every page has a link-preview card, and the site has a `robots.txt`. Fixed in #335. |
| [T136](T136-grade-values-in-telegram.md) | [#339](https://github.com/pierreofficial/mcp-giu/issues/339) | Show grades in Telegram with /grades on | Done | Owner request: a student who sends `/grades on` gets new midterm and course grades in the message, hidden until tapped. Off by default; grade messages then suggest it. |
| [T137](T137-stateless-mcp.md) | [#345](https://github.com/pierreofficial/mcp-giu/issues/345) | Stateless MCP over Streamable HTTP | Done | The hosted server keeps no MCP sessions, so an open chat keeps working after a deploy or a long break. Bottom layer of the stack T137, T138, T143. |
| [T138](T138-log-refused-mcp-requests.md) | [#348](https://github.com/pierreofficial/mcp-giu/issues/348) | Log refused /mcp requests | Done | An error response on `/mcp` writes one log event with the method, status and duration, and nothing about the caller, so a failed connection can be seen. Middle layer of the stack T137, T138, T143. |
| [T141](T141-clearer-telegram-messages.md) | [#341](https://github.com/pierreofficial/mcp-giu/issues/341) | Clearer Telegram messages | In Review | Rows not graded yet are no longer announced, every message shows the course as "Name (CODE)", and the messages get a clearer layout. |
| [T142](T142-owner-dashboard.md) | [#343](https://github.com/pierreofficial/mcp-giu/issues/343) | Owner dashboard on Azure | Done | One page in the Azure Portal with students, tool use, errors, sign-ins, notifications and health, in totals only. |
| [T143](T143-wait-instead-of-refusing.md) | [#350](https://github.com/pierreofficial/mcp-giu/issues/350) | Wait for the rate limit instead of refusing | Done | A tool call over the student's own request limit waits up to about 15 seconds for its turn, for every CMS and portal tool, so a question about all courses no longer fails partway. The limit is unchanged. Top layer of the stack T137, T138, T143. |
| [T144](T144-complete-file-reading.md) | [#346](https://github.com/pierreofficial/mcp-giu/issues/346) | Course files reach the AI complete | Done | Notebooks, equations, wrapped text and charts are read, drawings and broken formulas point to `view_page`, and a file cut off by the OCR limit keeps its pages. |
| [T145](T145-lecture-images-with-text.md) | [#354](https://github.com/pierreofficial/mcp-giu/issues/354) | Important lecture drawings reach the AI with the text | Done | `read_file` attaches the images of up to 3 important pages next to their text, and lists the others with `view_page` calls. |
| [T146](T146-website-deploys-and-previews.md) | [#356](https://github.com/pierreofficial/mcp-giu/issues/356) | Website merges always deploy, Dependabot gets no previews | In Review | Closing a PR no longer cancels the production deploy of the website, Dependabot's PRs run the checks without a preview, and TypeScript 7 waits for `@astrojs/check`. |
| [T147](T147-images-per-part.md) | [#360](https://github.com/pierreofficial/mcp-giu/issues/360) | Every important image reaches the AI while it reads | In Review | A `read_file` part ends at the text limit or at 8 important images, so reading to "End of file" gives them all, and the footer says how many are still to come. |
| [T148](T148-study-skills.md) | [#362](https://github.com/pierreofficial/mcp-giu/issues/362) | A library of study skills | In Review | `outline` takes a `task` (explain, summary, question, revision, practice) and starts its reply with the rules for that request, so a small question no longer reads the whole course. |
| [T149](T149-fast-page-images.md) | [#373](https://github.com/pierreofficial/mcp-giu/issues/373) | Page images arrive fast, and only where the app can show them | In Review | A page no longer waits behind OCR, `view_page` opens several pages in one call, and `read_file` gives each AI app the images it can see or says which drawings it can't. |
| [T150](T150-pdf-tables.md) | [#372](https://github.com/pierreofficial/mcp-giu/issues/372) | Tables in PDFs reach the AI as tables | In Review | A table drawn with lines in a PDF arrives as a Markdown table with exactly the page's words; doubtful ones keep the plain text, and stored files are read again in the background. |
| [T151](T151-skills-and-search.md) | [#379](https://github.com/pierreofficial/mcp-giu/issues/379) | Stronger study skills and search that finds the right page | In Review | The study skills make the AI explain a lecture's drawings, and fit each app. `search` also finds other forms of the words and pages with only some of them, after the exact matches. |
| [T152](T152-small-fixes.md) | [#365](https://github.com/pierreofficial/mcp-giu/issues/365) | Small infrastructure, typing and lockfile fixes | In Review | An Infra run keeps the redirect from `unimcp.online`, types-openpyxl is updated, and the website's lockfile uses only the public npm registry. |
| [T153](T153-download-without-connection.md) | [#368](https://github.com/pierreofficial/mcp-giu/issues/368) | Download files without holding a database connection | In Review | A new file's download no longer keeps a database connection, so 16 or more students opening new files at once don't freeze the server for everyone |
| [T154](T154-ocr-threads.md) | [#370](https://github.com/pierreofficial/mcp-giu/issues/370) | Run OCR on one thread | In Review | Scanned pages and pictures are read faster: OCR no longer runs two threads on the worker's one CPU |
| [T155](T155-ocr-models.md) | [#377](https://github.com/pierreofficial/mcp-giu/issues/377) | Read scanned pages and pictures with the PP-OCRv6 models | In Review | Scanned pages and pictures are read with far fewer lost words and numbers, and pictures in about a third of the time |
| [T156](T156-course-page-parsing.md) | [#378](https://github.com/pierreofficial/mcp-giu/issues/378) | Read course pages without stopping the server | In Review | A course page is parsed about ten times faster, so opening course pages no longer holds up other students |
| [T157](T157-no-output-schemas.md) | [#375](https://github.com/pierreofficial/mcp-giu/issues/375) | Tools stop publishing an output schema | In Review | The tool list is smaller, and it is the first of two steps to stop sending each reply's text twice |
| [T158](T158-wait-for-the-cms-cap.md) | [#385](https://github.com/pierreofficial/mcp-giu/issues/385) | Wait for the CMS cap instead of failing | In Review | When many students use the server at once, a tool call waits for its turn at the CMS, until 40 seconds after it started at most, instead of failing with "try again" |
| [T159](T159-one-course-list-page.md) | [#383](https://github.com/pierreofficial/mcp-giu/issues/383) | Read one course list page instead of two | In Review | A new conversation needs one CMS request fewer, because `list_courses` reads the page the other course tools read anyway |
| [T160](T160-renew-ocr-text.md) | [#386](https://github.com/pierreofficial/mcp-giu/issues/386) | Read already OCR'd text again with the new models | In Review | Scanned pages and pictures of stored files get their text from the new models in the background, and keep the old text until then |
| [T161](T161-faster-ci-tests.md) | [#388](https://github.com/pierreofficial/mcp-giu/issues/388) | CI tests finish well before the time limit | In Review | The same tests run in three parts at the same time, so a slow runner no longer cancels a healthy pull request |
| [T162](T162-web-on-one-core.md) | [#392](https://github.com/pierreofficial/mcp-giu/issues/392) | Keep the web process on one CPU core | Done | Closed as won't do: on Azure machines it made no clear difference, and neither did 1 CPU instead of 0.5. Load tests now run on a GitHub runner, not on Docker Desktop alone. |
| [T163](T163-load-course-on-open.md) | [#394](https://github.com/pierreofficial/mcp-giu/issues/394) | Load the whole course when a student opens it | In Review | After a student opens a course, the server downloads the rest of its files for a short time, so search covers the whole course. Search names the files still unread and uses only the files on the course page now. |
| [T164](T164-unread-pictures.md) | [#395](https://github.com/pierreofficial/mcp-giu/issues/395) | Read the text in transparent and small pictures | In Review | Small diagrams, code and tables, and pictures with some kinds of transparency, get their words in the text and in search; logos and icons don't |
| [T165](T165-hidden-text.md) | [#396](https://github.com/pierreofficial/mcp-giu/issues/396) | Mark text that is hidden on the page | In Review | White words on white paper in a PDF are marked in the text, so the AI tells the student they are there |
| [T170](T170-grade-context.md) | [#408](https://github.com/pierreofficial/mcp-giu/issues/408) | Grade weights and a grades skill | In Review | Asked for a grade or the mark needed in the final, the AI gets the course's own grade weights with their file and page, and the rules to calculate without guessing |

## M10 order

M10 ([P10](../prd/P10-file-reading-quality.md), [D14](../tdr/D14-compact-complete-file-reading.md) decision 1) measures first and optimises after:

1. **Measure:** [T083](T083-reading-benchmark.md) (reading benchmark and coverage test), then [T102](T102-concurrency-load-test.md) (load test).
2. **Baseline report:** both run on current `main`; the results are committed and reported to the owner before any optimisation starts.
3. **Optimise**, each PR with before/after tables from the same T083 and T102 runs:
   - [T101](T101-worker-priority-chunked-ocr.md) is independent of the stack and can land first;
   - [T084](T084-compact-page-text.md) → [T085](T085-token-budgeted-chunks.md) → [T086](T086-outline-tool.md) → [T087](T087-mcp-prompts.md) run as a dependent PR stack. T087 also waits for T101.
4. **Final summary:** T087's PR compares the full baseline with the end result.
5. **Completeness:** [T144](T144-complete-file-reading.md) after M10's other tasks: content that was lost or not pointed to, with the same benchmarks before and after (owner request).
6. **Images:** [T145](T145-lecture-images-with-text.md) after T144: the images of important pages come with the text (owner request).
7. **Every image:** [T147](T147-images-per-part.md) after T145: parts end on images too, so a full read gives them all (owner request).
8. **Study skills:** [T148](T148-study-skills.md) after T147: the reading rules fit the kind of request (owner request).
9. **Fast images:** [T149](T149-fast-page-images.md) after T147: pages are drawn at once, and each app gets the images it can see (owner request).
10. **Skills and search:** [T151](T151-skills-and-search.md) after T149: the skills are measured and rewritten, and search finds the right page more often (owner request).

## M13 order

M13 ([P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) builds the public website, where the privacy page and the student guide live:

1. [T103](T103-website-scaffold-and-deploy.md) first: the site skeleton, the Static Web App and the deploy pipeline, on the free `*.azurestaticapps.net` address.
2. [T104](T104-landing-page-and-site-design.md) starts with a first concept on a preview URL; the owner confirms the visual direction (T104 Q3) before the full build.
3. In parallel after T103: [T105](T105-generated-tools-reference.md) (tools page), [T106](T106-example-prompts-and-faq.md) (prompts and FAQ) and [T070](T070-privacy-and-risk-page.md) (privacy and terms); then [T107](T107-server-links-to-website.md) points the server's pages to the privacy page.
4. [T071](T071-student-guide.md) (guides) after T104 and the client results of [T072](T072-client-compatibility-check.md).
5. [T108](T108-website-custom-domain.md) once the server is live on its domain ([T068](T068-domain-and-https.md)); the server moves to `connect.giu.unimcp.online` before any student connects.
6. [T129](T129-phone-settings-links.md) after T071: phone-friendly settings links in the guides.
7. [T134](T134-connector-name-giu-mcp.md) after T129: the guides name the connector "GIU MCP".
8. The beta launch ([T073](T073-beta-launch.md)) waits for all of M13.

## M14 order

M14 ([P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)) was accepted on 2026-12-22 after the security review. Its issues ([#267](https://github.com/pierreofficial/mcp-giu/issues/267) to [#283](https://github.com/pierreofficial/mcp-giu/issues/283)) exist on [project 4](https://github.com/users/pierreofficial/projects/4); each task is `Ready` once its dependencies are done:

1. [T111](T111-d18-security-review.md) first: the security review (done; its fixes are in the tasks below).
2. In parallel after T111: [T112](T112-telegram-bot-setup.md) (bot), [T113](T113-notifications-data-model.md) (tables), [T124](T124-notifier-infrastructure.md) (infrastructure) and [T125](T125-notifications-privacy-and-website.md) (privacy page and website).
3. [T114](T114-notifications-key.md) and [T116](T116-shared-rate-budget.md) after T113; then [T115](T115-telegram-link-flow.md) (after T112 and T114) and [T117](T117-notifier-service-and-scheduler.md) (after T114 and T116).
4. The checks after T117, in any order: [T118](T118-cms-feed-notifications.md) → [T119](T119-announcement-change-notifications.md), [T120](T120-attendance-and-exam-seat-notifications.md), [T121](T121-grade-notifications.md); and [T122](T122-password-stopped-alert.md) → [T123](T123-password-expiry-estimate.md) (also after T115).
5. [T126](T126-notifications-monitoring-and-alerts.md) after T117 and T124. Students are offered the feature only when T125 is live and after the beta launch ([T073](T073-beta-launch.md)).
6. Phase 2: [T127](T127-per-session-attendance-notifications.md), after phase 1 runs in production.
7. [T130](T130-notifications-pages-match-the-bot.md) after T125 and the checks: the website shows the real messages. Its follow-up [T133](T133-turn-notifications-pages-on.md) turns `NOTIFICATIONS_LIVE` on when the owner has checked the bot.
8. [T136](T136-grade-values-in-telegram.md) after T121: `/grades on` shows new grades in the messages (owner request, amends P13 R16 and D18).
9. [T141](T141-clearer-telegram-messages.md) after T136: no message for a row not graded yet, course names everywhere and clearer layouts (owner request).
