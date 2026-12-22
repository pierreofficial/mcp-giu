# mcp-giu

An MCP server that lets AI assistants read the GIU university CMS (`https://cms.giu-uni.de`). It never changes anything in a student's CMS or portal account.

A student adds one URL to their AI assistant (Claude web, mobile or desktop, or any client that supports remote MCP with OAuth). They log in once with their university account. From then on the assistant can list their courses, read weekly content and course announcements, follow the notification feed, read the lecture files themselves, and connect information across courses. The student does not have to download and upload PDFs, and installs nothing.

> **Status: milestone M1 in progress.** The Python project skeleton exists; no features are implemented yet. This repository holds the product requirements, technical decisions and engineering docs that the build follows. Delivery happens milestone by milestone through pull requests (see the [roadmap](docs/engineering/roadmap.md)).

## How it works (short version)

- The CMS is an ASP.NET WebForms site with NTLM login and **no API**, so the server reads its HTML pages over HTTPS with NTLM ([D01](docs/tdr/D01-http-scraping-with-ntlm.md)).
- **Production is a hosted remote MCP server** (Streamable HTTP + OAuth 2.1) in Europe, for all GIU students ([D02](docs/tdr/D02-hosted-remote-mcp-as-production.md)). A local stdio mode exists only for development and testing.
- The server never stores a plain password. It keeps an encrypted NT hash whose key lives only in the student's OAuth token ([D04](docs/tdr/D04-nt-hash-vault-per-connection-key.md)).
- The server can only read the CMS and the portal: it never changes anything in a student's CMS or portal account. Every request to the CMS passes a read-only allow-list ([D08](docs/tdr/D08-read-only-request-allow-list.md)). Every tool that only reads is marked read-only with MCP tool annotations, so AI apps can offer to "Always allow" them once ([T109](docs/tasks/T109-tool-annotations-grades-default.md)). The three Telegram tools change only the student's own GIU MCP notification settings, so they are not marked read-only ([T115](docs/tasks/T115-telegram-link-flow.md)). The approval stays with the student in their AI app.

## MCP tools

No tool changes anything in the CMS or the portal. Every tool is read-only except the three Telegram notification tools, which change only the student's GIU MCP notification settings. The [tools reference](https://lemon-glacier-0495f190f.4.azurestaticapps.net/tools/) on the website lists each one with its description and parameters; it is generated from the server's tool definitions (`site/src/data/tools.json`), so it can't drift from the code.(https://lemon-glacier-0495f190f.4.azurestaticapps.net/tools/) on the website lists each one with its description and parameters; it is generated from the server's tool definitions (`site/src/data/tools.json`), so it can't drift from the code.

| What it reads | Tools |
|---|---|
| Courses and announcements | `overview`, `list_courses`, `get_course`, `get_announcements`, `get_notifications`, `get_notification` |
| Files | `outline`, `read_file`, `view_page` (PDF with OCR, PPTX, DOCX, XLSX, ZIP, images, text; course or student archive files) |
| Search and sync | `search`, `sync`, `search_archive` (the shared student archive, mainly past exams and quizzes) |
| Group chat | `get_group_chat` (read-only, never posts) |
| Schedule and attendance | `get_my_schedule`, `get_attendance_warnings`, `get_attendance_detail`, `get_exam_seats` |
| Grades, only with grade access, which the student turns on at sign-in | `get_midterm_results`, `get_course_grades`, `get_transcript`, `get_previous_semester_grades` |
| Service status | `get_portal_service_status`, `get_pending_evaluations` |
| Telegram notifications (change only GIU MCP's own settings; coming soon) | `telegram_link`, `get_notification_settings`, `set_notification_settings` |

For every course file (lectures, labs, assignments, sheets), M10 brings compact lossless text, token-budgeted `read_file` chunks and partial reads while OCR runs ([P10](docs/prd/P10-file-reading-quality.md)).

Details: [P02](docs/prd/P02-courses-and-content.md) to [P06](docs/prd/P06-group-chat.md), [P09](docs/prd/P09-student-archive.md) for the student archive, and [P10](docs/prd/P10-file-reading-quality.md) for file reading quality.

## Study prompts

The server also offers study prompts, which clients like Claude show as ready-made actions. Each works with any course material and takes an optional `language` (`ar` or `en`): `summarize_course`, `explain_file`, `exam_prep`, `quiz_me`, `whats_new`, `cheat_sheet`, `flashcards`, `catch_up`, `study_plan`, `assignment_guide` (hints only, never a full solution) and `connect_topics`. A prompt that covers several files has the assistant read each one to the end before answering, and ends the answer with a coverage line such as `Read 18/18 files: 11 lectures, 5 labs, 2 sheets.` Details: [design-system: file reading quality](docs/engineering/design-system.md#file-reading-quality-planned-m10) and [T087](docs/tasks/T087-mcp-prompts.md).

## Documentation

Start at the [docs index](docs/README.md).

| Folder | Contents |
|---|---|
| [`docs/prd/`](docs/prd/) | Product requirements (P01, P02, ...): what we build and why |
| [`docs/tdr/`](docs/tdr/) | Technical decision records (D01, D02, ...): how and why we chose it |
| [`docs/engineering/`](docs/engineering/) | Architecture, CMS reference, data model, security, design system, testing, operations, roadmap, dev setup |
| [`docs/tasks/`](docs/tasks/) | Tasks (T001, T002, ...): the plan split into focused, testable units of work |
| [`.github/skills/`](.github/skills/) | Agent skills for recurring tasks in this repo |

AI agents working in this repository must read [AGENTS.md](AGENTS.md) first.

## Privacy and safety in one paragraph

The server only reads from the CMS and cannot post, rate, delete or mark anything as seen. Each student's data is visible only to that student. Content the student asks about, including group-chat messages that contain other students' names, is sent to the student's own AI provider. The server stores an encrypted form of the university password (the NT hash) that it can only unlock with a key held in the student's token. Disconnecting deletes it. See [P08](docs/prd/P08-privacy-and-trust.md) and [security](docs/engineering/security.md).

## Disclaimer

This is an independent student project. It is not affiliated with or endorsed by the German International University (GIU).
