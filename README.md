# mcp-giu

An MCP server that gives AI assistants **read-only** access to the GIU university CMS (`https://cms.giu-uni.de`).

A student adds one URL to their AI assistant (Claude web, mobile or desktop, or any client that supports remote MCP with OAuth). They log in once with their university account. From then on the assistant can list their courses, read weekly content and course announcements, follow the notification feed, read the lecture files themselves, and connect information across courses. The student does not have to download and upload PDFs, and installs nothing.

> **Status: milestone M1 in progress.** The Python project skeleton exists; no features are implemented yet. This repository holds the product requirements, technical decisions and engineering docs that the build follows. Delivery happens milestone by milestone through pull requests (see the [roadmap](docs/engineering/roadmap.md)).

## How it works (short version)

- The CMS is an ASP.NET WebForms site with NTLM login and **no API**, so the server reads its HTML pages over HTTPS with NTLM ([D01](docs/tdr/D01-http-scraping-with-ntlm.md)).
- **Production is a hosted remote MCP server** (Streamable HTTP + OAuth 2.1) in Europe, for all GIU students ([D02](docs/tdr/D02-hosted-remote-mcp-as-production.md)). A local stdio mode exists only for development and testing.
- The server never stores a plain password. It keeps an encrypted NT hash whose key lives only in the student's OAuth token ([D04](docs/tdr/D04-nt-hash-vault-per-connection-key.md)).
- The server can only read. Every request to the CMS passes a read-only allow-list ([D08](docs/tdr/D08-read-only-request-allow-list.md)), and every tool is marked read-only with MCP tool annotations, so AI apps can offer to "Always allow" them once ([T109](docs/tasks/T109-tool-annotations-grades-default.md)). The approval stays with the student in their AI app.

## Planned MCP tools

| Tool | What it does |
|---|---|
| `list_courses` | Courses from the current and previous seasons |
| `get_course` | A course's announcements (as Markdown) and its weeks and items |
| `get_announcements` | Announcements of all courses at once, with what changed since last seen |
| `get_notifications` / `get_notification` | The cross-course notification feed and single notifications |
| `get_group_chat` | Recent course group-chat messages (read-only) |
| `read_file` | Text of a course file (PDF with OCR, PPTX, DOCX, XLSX, ZIP, text), or of a student archive file by its `archiveId` |
| `view_page` | One PDF page, PPTX slide or PNG/JPG file as an image, or a Word page's pictures (course or student archive file) |
| `outline` | Every file of a course by week with its state (ready, processing, not downloaded, can't be read) and size in pages, tokens and `read_file` calls, or a file's pages, slides or sheets with their titles, so the AI can plan before reading. Never downloads anything |
| `search` | Full-text search across the student's courses and files. With a `course`, it says when some of the course's files are not read yet, so results may be incomplete |
| `overview` | What's new across all courses, linked to weeks and files |
| `sync` | Pre-fetches courses and file text so `search` covers everything |
| `search_archive` | Searches the shared student archive (mainly past exams and quizzes) for the student's own courses; every hit is labelled "student archive, may be outdated" |
| `get_exam_seats` | The student's exam hall and seat for each published exam, from the student portal |
| `get_attendance_warnings` | Courses with an attendance warning from the student portal, with each level's meaning (3 = dropped from the course) |
| `get_portal_service_status` | Whether each seasonal student-portal service (change group, summer registration, electives, exam excuse, remarking, ...) is open, with the portal's reason when closed |
| `get_my_schedule` | The student's weekly timetable from the student portal, or one day of it (`today`, `tomorrow` or a weekday in English or Arabic, in Cairo time) |
| `get_midterm_results` | The student's midterm percentage per course, from the student portal. Only with grade access, which the student turns on at sign-in ([T093](docs/tasks/T093-get-midterm-results.md)) |
| `get_pending_evaluations` | Staff and course evaluations still to do on the student portal (they lock the transcript); read-only, never submits |
| `get_course_grades` | The student's quiz and assignment grades for one course, from the student portal (a read-only course selection). Only with grade access ([T097](docs/tasks/T097-get-course-grades.md)) |
| `get_transcript` | The student's transcript (courses, grades, credit hours) and GPA for one study year, the latest by default; while it is locked, the evaluations still to do. Only with grade access ([T099](docs/tasks/T099-get-transcript.md)) |
| `get_attendance_detail` | Each session of one course on the student portal, attended or absent, with absences by session type and the course's warning level |
| `get_previous_semester_grades` | The student's grades from a past semester: a season's courses and midterm results, or one course's quiz and assignment grades, from the student portal (read-only season and course selections). Only with grade access ([T100](docs/tasks/T100-get-previous-semester-grades.md)) |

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
