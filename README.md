<a href="https://giu.unimcp.online"><img src="docs/images/social-preview.png" alt="GIU MCP: Stop downloading PDFs. Ask your AI about your actual GIU courses." width="100%"></a>

# GIU MCP

**Ask your AI about your actual GIU courses.** GIU MCP connects Claude, ChatGPT, Gemini and other AI apps to your German International University CMS and student portal, so you can just ask about your lectures, announcements, schedule, attendance and grades instead of downloading PDFs.

[![CI](https://github.com/pierreofficial/mcp-giu/actions/workflows/ci.yml/badge.svg)](https://github.com/pierreofficial/mcp-giu/actions/workflows/ci.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-2342c9)](LICENSE)
[![Website](https://img.shields.io/badge/website-giu.unimcp.online-ff6fb5)](https://giu.unimcp.online)
[![Read-only](https://img.shields.io/badge/CMS%20access-read--only-16151a)](#privacy-and-safety)

**[Get started](https://giu.unimcp.online/get-started/)** · [Example prompts](https://giu.unimcp.online/prompts/) · [Tools](https://giu.unimcp.online/tools/) · [FAQ](https://giu.unimcp.online/faq/) · [Privacy](https://giu.unimcp.online/privacy/)

> An independent student project. Not affiliated with or endorsed by the German International University (GIU).

## For GIU students

You don't need to know what "MCP" is. It's the plug that lets an AI app open your GIU stuff for you. You add one address to your AI app, sign in once with your GIU username and password, and then you just ask, in your own words:

- *"What's new in my courses this week?"*
- *"Explain open addressing like I'm cramming. Which slides?"*
- *"Make me flashcards from lectures 5 to 8 of Data Structures."*
- *"Do I have any attendance warnings? Where's my exam seat?"*

It opens your course files (PDF, slides, Word, Excel, ZIP, Jupyter notebooks, even scanned pages), reads the announcements and tells you which lecture and slide the answer came from. It works on your phone too, and it's free (the free plans of Claude, ChatGPT and Gemini work).

### Connect in about 2 minutes

Pick your app and follow the step-by-step guide on the website:

| App | Guide |
|---|---|
| Claude (web, phone, desktop) | [giu.unimcp.online/get-started/claude](https://giu.unimcp.online/get-started/claude/) |
| ChatGPT | [giu.unimcp.online/get-started/chatgpt](https://giu.unimcp.online/get-started/chatgpt/) |
| Gemini | [giu.unimcp.online/get-started/gemini](https://giu.unimcp.online/get-started/gemini/) |
| VS Code | [giu.unimcp.online/get-started/vscode](https://giu.unimcp.online/get-started/vscode/) |
| Cursor | [giu.unimcp.online/get-started/cursor](https://giu.unimcp.online/get-started/cursor/) |
| Claude Code | [giu.unimcp.online/get-started/claude-code](https://giu.unimcp.online/get-started/claude-code/) |

Any other app that supports remote MCP servers with sign-in (OAuth) works too. The address to add is:

```text
https://connect.giu.unimcp.online/mcp
```

Done with it? [Disconnect](https://giu.unimcp.online/get-started/disconnect/) and your saved sign-in is deleted.

## Screenshots

<table>
  <tr>
    <td colspan="2"><img src="docs/images/landing-desktop.png" alt="The GIU MCP website: Stop downloading PDFs. Ask your AI about your actual GIU courses."></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><img src="docs/images/landing-phone.png" alt="The website on a phone" width="300"><br><sub>The website on a phone</sub></td>
    <td width="50%" align="center" valign="top"><img src="docs/images/sign-in.png" alt="The sign-in page: connect your GIU CMS to Claude, with the read-only promise and the grades and Telegram options" width="360"><br><sub>The one-time sign-in page</sub></td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/guide-claude.png" alt="The Claude setup guide with an animated illustration of each step"><br><sub>Setup guide for each app</sub></td>
    <td width="50%" valign="top"><img src="docs/images/notifications.png" alt="The Telegram notifications page"><br><sub>Telegram notifications from GIU Alerts</sub></td>
  </tr>
</table>

<sub>The chats in these images use a made-up demo course. No real student data is shown.</sub>

## What it can do

| Ask about | What GIU MCP reads for your AI |
|---|---|
| Courses and announcements | Your course list, each course's weekly content and announcements, the CMS notification feed, and what changed since you last asked |
| Course files | Lectures, labs, sheets and assignments: PDF (with OCR for scanned pages), PPTX, DOCX, XLSX, ZIP, images and text. It can show the actual page or slide, too |
| Search | Full-text search across your courses, plus the shared student archive of past exams and quizzes |
| Group chats | Your course group chats (it reads them, never sends messages) |
| Schedule and attendance | Your timetable, attendance warnings and details, and exam seats from the student portal |
| Grades | Midterm results, course grades, transcript and previous semesters, only if you leave **Let my assistant read my grades** ticked at sign-in |
| Study prompts | Ready-made actions in apps like Claude: summarize a course, explain a file, exam prep, quiz me, flashcards, cheat sheet, catch up, study plan, assignment hints (never full solutions) and connecting topics, in English or Arabic |

**Telegram notifications are live.** **GIU Alerts** ([@mcpuni_bot](https://t.me/mcpuni_bot)) messages you when new slides or announcements are posted, an announcement is edited, an attendance warning or exam seat appears, or a grade is out (never the grade itself). The **Notify me on Telegram** box on the sign-in page is ticked by default, but nothing is sent until you open GIU Alerts in Telegram and tap **Start**. Don't want them? Untick the box or just don't tap Start; once they're on, send `/stop` to the bot any time. The [notifications page](https://giu.unimcp.online/notifications/) explains what is checked and the trade-off.

The full list of 26 tools, with their parameters, is on the [tools reference](https://giu.unimcp.online/tools/). It is generated from the server's own tool definitions, so it can't drift from the code.

## Privacy and safety

- **Read-only.** GIU MCP can't post, delete, rate or mark anything as seen in your CMS or portal. Every request to the university passes a read-only allow-list ([D08](docs/tdr/D08-read-only-request-allow-list.md)), and every tool that only reads is marked read-only, so AI apps can let you "Always allow" it. The only tools that change anything are the three Telegram ones, and they change only your own GIU MCP notification settings.
- **Your password isn't stored.** The server keeps only an encrypted form of it (the NT hash), locked with a key that only your AI app's token holds ([D04](docs/tdr/D04-nt-hash-vault-per-connection-key.md)). Disconnecting deletes it; changing your GIU password also cuts access.
- **Only you see your data.** Each student's data is visible only to that student. Content you ask about is sent to your own AI provider (for example Anthropic or OpenAI), as with anything you paste into a chat.
- **Hosted in Europe** on Azure (Switzerland North) ([D15](docs/tdr/D15-azure-container-apps-hosting.md)).

Read the plain-language [privacy page](https://giu.unimcp.online/privacy/) for what is stored, for how long, and the risks. Found a security problem? See [SECURITY.md](SECURITY.md).

## For developers

GIU MCP is a Python 3.12 remote MCP server (FastMCP, Streamable HTTP, OAuth 2.1 with dynamic client registration and PKCE). The GIU CMS is an ASP.NET WebForms site with NTLM login and no API, so the server reads its HTML pages over HTTPS ([D01](docs/tdr/D01-http-scraping-with-ntlm.md)).

```mermaid
flowchart LR
    student["Student"] --> ai["AI app<br/>Claude, ChatGPT, Gemini, ..."]
    ai -->|"MCP over HTTPS<br/>OAuth bearer token"| web["web<br/>/mcp, OAuth, sign-in page"]
    student -.->|"signs in once"| web
    web -->|"read-only allow-list<br/>NTLM"| cms["GIU CMS"]
    web -->|"GET only"| portal["GIU student portal"]
    web --> db[("Postgres<br/>encrypted vault, cache,<br/>search, jobs")]
    worker["worker<br/>extract, OCR, render<br/>no credentials"] --> db
    web --> files[("file store")]
    worker --> files
```

- **One Docker image, separate processes.** `web` serves MCP, OAuth and the sign-in page, and is the only process that talks to the CMS. `worker` extracts text, runs OCR and renders pages; it never sees credentials ([D09](docs/tdr/D09-web-owns-cms-worker-has-no-credentials.md)). An opt-in `notifier` sends the Telegram notifications ([D18](docs/tdr/D18-opt-in-notifications-key-and-background-checks.md)).
- **Storage:** Postgres for users, the encrypted vault, OAuth records, caches, full-text search and the job table ([D05](docs/tdr/D05-postgres-storage-and-search.md)).
- **Safety rails:** per-user isolation, per-user and global rate limits, kill switches, and a 401 from the university is never retried, so a wrong password can't lock a student's account.
- **Infrastructure** as code in [`infra/`](infra/) (Bicep, Azure Container Apps). The website in [`site/`](site/) is Astro + Starlight on Azure Static Web Apps ([D17](docs/tdr/D17-static-website-on-azure-static-web-apps.md)).

More in [architecture](docs/engineering/architecture.md) and [security](docs/engineering/security.md).

### Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker. Dev mode runs the same tools over stdio with your own GIU account from a git-ignored `.env`:

```sh
gh repo clone pierreofficial/mcp-giu
cd mcp-giu
uv sync                                   # Python 3.12 and the locked dependencies
uv run pytest                             # unit and integration tests
cp .env.example .env                      # then fill in your own values; never commit it
docker compose up                         # Postgres, migrations, the server and the worker
uv run --env-file .env mcp-giu stdio      # or: one account over stdio, for an MCP client
```

The full guide, including hosted mode, the Docker image, migrations and every environment variable, is in [dev setup](docs/engineering/dev-setup.md). Testing is described in [testing](docs/engineering/testing.md).

### Documentation

Everything we know and have decided lives in [`docs/`](docs/README.md):

| Folder | Contents |
|---|---|
| [`docs/prd/`](docs/prd/) | Product requirements (P01, P02, ...): what we build and why |
| [`docs/tdr/`](docs/tdr/) | Technical decision records (D01, D02, ...): how and why we chose it |
| [`docs/engineering/`](docs/engineering/) | Architecture, CMS reference, data model, security, design system, testing, operations, roadmap, dev setup |
| [`docs/tasks/`](docs/tasks/) | Tasks (T001, T002, ...): the plan split into focused, testable units of work |
| [`docs/brand/`](docs/brand/) | Brand guidelines: logo, GIU co-brand, colour and type |
| [`.github/skills/`](.github/skills/) | Agent skills for recurring tasks in this repo |

AI coding agents working in this repository must read [AGENTS.md](AGENTS.md) first.

## Contributing

Bug reports and ideas are welcome in [issues](https://github.com/pierreofficial/mcp-giu/issues). Please never paste your password, student ID, grades or real CMS pages into an issue. To change code, read [CONTRIBUTING.md](CONTRIBUTING.md) first: the CMS must stay read-only, and docs change together with the code.

## License

[GNU Affero General Public License v3.0](LICENSE). If you run a modified version as a network service, you must offer its source to its users.

GIU's name and logo belong to the German International University and appear only to say which university this works with.
