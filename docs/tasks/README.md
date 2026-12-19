# Tasks

Tasks split the plan into focused pieces of work. Each task solves **one problem**, follows the scope in the [PRDs](../prd/) and [decision records](../tdr/), and is numbered `TXXX` in sequence. Milestones M1–M8 are described in the [roadmap](../engineering/roadmap.md).

Each task file has front matter (`id`, `title`, `status`, `milestone`, `related_prds`, `related_decisions`, `depends_on`, `pr`) and these sections, in order: **What**, **Why**, **How**, **Acceptance criteria**, **Blockers**, **Open questions**. New tasks start from [`_template.md`](_template.md). Tasks contain no assumptions: anything the plan and docs don't decide is an open question, and every answer is recorded in the task's Open questions table.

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
| [open-pr](../../.github/skills/open-pr/SKILL.md) | Open the task's pull request |
| [run-task](../../.github/skills/run-task/SKILL.md) | Run all of the above end to end |

## All tasks

One line per task. Keep this table in sync with each task's front matter.

| ID | Title | Status | Description |
|---|---|---|---|
| [T001](T001-project-skeleton.md) | Python project skeleton | Ready | uv project with Python 3.12, the package layout and pytest. |
| [T002](T002-docker-image.md) | Docker image with LibreOffice | Ready | One Docker image with the app and headless LibreOffice, used for both web and worker. |
| [T003](T003-docker-compose-dev.md) | docker compose for development | Ready | docker compose with the app and Postgres for local development. |
| [T004](T004-database-access-and-migrations.md) | Database access and migrations | Blocked | Choose and wire the Postgres driver and migration tool; tables come in later tasks. |
| [T005](T005-ci-pipeline.md) | CI pipeline | Blocked | GitHub Actions running tests with a Postgres service container and building the image. |
| [T006](T006-config-and-secret-types.md) | Configuration and secret types | Blocked | Settings from environment variables, with secret values wrapped so they never print. |
| [T007](T007-cms-request-allow-list.md) | CMS request allow-list | Ready | One deny-by-default gate that every outgoing CMS request must pass. |
| [T008](T008-cms-ntlm-client.md) | CMS HTTP client with NTLM | Ready | requests + requests-ntlm client with NT-hash login, the allow-list and no retry on 401. |
| [T009](T009-user-context-session-pool.md) | UserContext and per-user session pool | Ready | Per-call UserContext and one reused, re-authenticating CMS session per user. |
| [T010](T010-per-user-rate-limiter.md) | Per-user rate limiter toward the CMS | Blocked | Limit CMS requests per user so one student can't flood the CMS. |
| [T011](T011-stdio-dev-mode.md) | stdio dev mode | Ready | Run the MCP server over stdio with one account from env vars, for development only. |
| [T012](T012-list-courses-current.md) | list_courses for the current season | Ready | Course list parser and the list_courses tool for the current season. |
| [T013](T013-live-smoke-test.md) | Opt-in live smoke test | Ready | Read-only smoke test against the real CMS, only when GIU_LIVE=1. |
| [T014](T014-error-page-detection.md) | CMS error-page detection | Ready | Detect the HTTP 200 'does not exist' page and report not found. |
| [T015](T015-tool-output-helpers.md) | Tool output helpers | Blocked | Shared helpers for Markdown output, inline IDs, error codes and chunk footers. |
| [T016](T016-all-courses-previous-seasons.md) | Previous seasons in list_courses | Ready | Parse the all-courses page and support season=all or a season ID. |
| [T017](T017-course-page-parser.md) | Course page parser: weeks and items | Ready | Parse a course page into weeks and items with contentIds. |
| [T018](T018-announcements-to-markdown.md) | Announcements block to Markdown | Ready | Convert a course's announcements block to Markdown as-is, keeping tables and links. |
| [T019](T019-course-argument-resolution.md) | Course argument resolution | Blocked | Resolve a course argument given as a code, partial name or ID. |
| [T020](T020-get-course-tool.md) | get_course tool | Ready | Return a course's announcements, then weeks and items with contentIds. |
| [T021](T021-get-announcements-tool.md) | get_announcements tool | Ready | Return every course's announcements in one call. |
| [T022](T022-notifications-feed.md) | Notifications feed and get_notifications | Blocked | Parse the notification feed and expose get_notifications with filters and chunking. |
| [T023](T023-notification-detail.md) | get_notification tool | Ready | Return one notification's title, summary and details. |
| [T024](T024-chat-protocol-discovery.md) | Group chat protocol discovery | Ready | Document the chat page path, PageMethod URLs and formats; build synthetic fixtures. |
| [T025](T025-chat-allow-list-entries.md) | Chat entries in the allow-list | Ready | Allow exactly the two read-only chat POSTs (and the chat page path if needed). |
| [T026](T026-get-group-chat-tool.md) | get_group_chat tool | Blocked | Parse chat messages and expose get_group_chat, read-only. |
| [T027](T027-job-table-and-worker.md) | Job table and worker process | Ready | jobs table and a worker loop that claims jobs with SKIP LOCKED and has no credentials. |
| [T028](T028-file-store-tables.md) | Shared file store tables and image volume | Ready | files and file_pages tables plus the disk volume for downloads and images. |
| [T029](T029-file-download-in-web.md) | File download in the web process | Blocked | Web downloads /Uploads files with the student's session and queues an extract job. |
| [T030](T030-pdf-text-extraction.md) | PDF text extraction | Ready | Extract PDF text per page with PyMuPDF and flag pages with images. |
| [T031](T031-pdf-ocr.md) | OCR for scanned PDF pages | Blocked | OCR scanned PDF pages with rapidocr in the worker. |
| [T032](T032-pptx-extraction.md) | PowerPoint text extraction | Ready | Extract slide title, text boxes, tables and speaker notes per slide. |
| [T033](T033-docx-extraction.md) | Word text extraction | Ready | Extract Word headings, paragraphs and tables in order. |
| [T034](T034-xlsx-extraction.md) | Excel extraction | Ready | Extract each sheet as a Markdown table. |
| [T035](T035-plain-text-and-image-files.md) | Text, code and image files | Ready | Return code, txt and csv as-is; keep PNG/JPG for view_page. |
| [T036](T036-zip-inner-files.md) | ZIP listing and inner files | Ready | List ZIP contents and read each inner file by its own type. |
| [T037](T037-pdf-page-rendering.md) | PDF page rendering | Blocked | Render PDF pages to PNG with PyMuPDF for view_page. |
| [T038](T038-pptx-slide-rendering.md) | PowerPoint slide rendering | Blocked | Render slides via LibreOffice (PPTX to PDF once, then PyMuPDF), else embedded images. |
| [T039](T039-read-file-tool.md) | read_file tool | Blocked | Return extracted text with page/slide markers, chunked about 20 pages at a time. |
| [T040](T040-view-page-tool.md) | view_page tool | Ready | Return one PDF page or PPTX slide as an image. |
| [T041](T041-per-user-cache.md) | Per-user cache with TTLs | Blocked | Postgres cache per user with the plan's TTLs and refresh: true. |
| [T042](T042-file-access-rule.md) | File access rule | Blocked | file_access table; shared file content only for students whose own course page shows the link. |
| [T043](T043-full-text-index.md) | Full-text index | Blocked | search_docs table and tsvector indexes for announcements, items, notifications and file text. |
| [T044](T044-search-tool.md) | search tool | Blocked | Ranked search across the student's announcements, items, notifications and visible files. |
| [T045](T045-announcement-change-tracking.md) | Announcement change tracking | Blocked | Store each announcements version seen per user and show dated diffs. |
| [T046](T046-notification-linking.md) | Link notifications to course items | Ready | Match each notification to its course week/item/contentId. |
| [T047](T047-unseen-content-parser.md) | Home page unseen-content parser | Ready | Discover and parse the home page's unseen content list, read-only. |
| [T048](T048-overview-tool.md) | overview tool | Blocked | What's new across all courses: linked notifications, unseen content, announcement changes, deadlines. |
| [T049](T049-sync-tool.md) | sync tool | Blocked | Pre-fetch courses and optionally file text so search covers everything; returns progress. |
| [T050](T050-isolation-test-suite.md) | Isolation test suite | Ready | Two fake users; prove no tool returns the other user's data. |
| [T051](T051-streamable-http-server.md) | Streamable HTTP transport | Ready | Serve the same MCP tools over Streamable HTTP at /mcp. |
| [T052](T052-oauth-authorization-server.md) | OAuth 2.1 authorization server | Blocked | Authorization code with PKCE, dynamic client registration, access and refresh tokens. |
| [T053](T053-login-page.md) | Login and consent page | Ready | Login page that checks credentials with one NTLM request and explains the stored-hash risk. |
| [T054](T054-nt-hash-vault.md) | NT-hash vault with per-connection key | Blocked | Store only the NT hash, AES-256-GCM encrypted with a per-connection key carried in the token. |
| [T055](T055-login-attempt-limiter.md) | Login attempt limiter | Blocked | Limit failed attempts per username and per IP with an increasing delay. |
| [T056](T056-hosted-user-context.md) | Hosted UserContext and re-authentication | Blocked | Build UserContext from the token and vault; re-authenticate; first 401 invalidates. |
| [T057](T057-disconnect-and-delete.md) | Disconnect and data deletion | Blocked | Disconnect deletes the vault entry and revokes tokens; define full data deletion. |
| [T058](T058-vault-expiry-cleanup.md) | 90-day vault expiry | Ready | Delete vault entries unused for 90 days. |
| [T059](T059-global-cms-cap.md) | Global CMS request cap | Blocked | Cap total requests per second toward the CMS across all users. |
| [T060](T060-kill-switch.md) | Kill switch | Ready | One setting pauses all CMS traffic. |
| [T061](T061-structured-logging.md) | Structured logs without secrets | Ready | Structured logs that never contain secrets, with a scrub test. |
| [T062](T062-metrics-and-alerts.md) | Metrics, error tracking and alerts | Blocked | Request metrics, error tracking, and alerts on CMS error/401 spikes and parser breakage. |
| [T063](T063-health-endpoint.md) | Health endpoint | Ready | Health check endpoint for web, covering the database. |
| [T064](T064-staging-deployment.md) | Staging deployment | Blocked | Deploy the image to staging in Europe on each merge; full flow from Claude web. |
| [T065](T065-daily-backups.md) | Daily Postgres backups | Blocked | Daily Postgres backup with a tested restore. |
| [T066](T066-security-review.md) | Security review | Blocked | Security review before the repository goes public. |
| [T067](T067-make-repo-public.md) | Make the repository public | Ready | Switch the repository to public after the security review passes. |
| [T068](T068-domain-and-https.md) | Domain and HTTPS | Blocked | Own domain with automatic TLS. |
| [T069](T069-production-deployment.md) | Production deployment | Blocked | Production in Europe, deployed by tag. |
| [T070](T070-privacy-and-risk-page.md) | Privacy and risk page | Blocked | Privacy page written with Egypt's PDPL 151/2020 and GDPR in mind. |
| [T071](T071-student-guide.md) | Student guide | Blocked | Guide to adding the custom connector in Claude. |
| [T072](T072-client-compatibility-check.md) | Client compatibility check | Ready | Check Claude mobile end-to-end, plus VS Code and Cursor. |
| [T073](T073-beta-launch.md) | Beta launch | Blocked | A small beta group uses production before the public launch. |
