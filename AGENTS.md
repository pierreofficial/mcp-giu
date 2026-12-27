# AGENTS.md

Rules for AI coding agents (and humans) working in this repository. Read this file before you change anything.

## What this project is

`mcp-giu` is a hosted MCP server that gives a GIU student's AI assistant **read-only** access to the GIU CMS (`https://cms.giu-uni.de`). Production is a remote MCP server (Streamable HTTP + OAuth 2.1) used by many students. A local stdio mode exists only for development.

Current status: the service is live for students; work continues task by task. Each milestone's status is in the [roadmap](docs/engineering/roadmap.md).

## Read before you work

| If you are about to... | Read first |
|---|---|
| Do anything | [docs/README.md](docs/README.md), [architecture](docs/engineering/architecture.md), [security](docs/engineering/security.md) |
| Work on a task | [tasks/README.md](docs/tasks/README.md), the task file, skill [`run-task`](.github/skills/run-task/SKILL.md) (or [`plan-task`](.github/skills/plan-task/SKILL.md), [`implement-task`](.github/skills/implement-task/SKILL.md), [`review-task`](.github/skills/review-task/SKILL.md) one at a time) |
| Turn a new requirement into work | skill [`create-task`](.github/skills/create-task/SKILL.md) |
| Touch CMS requests or parsers | [cms-reference](docs/engineering/cms-reference.md), [D01](docs/tdr/D01-http-scraping-with-ntlm.md), [D08](docs/tdr/D08-read-only-request-allow-list.md), skill [`add-cms-parser`](.github/skills/add-cms-parser/SKILL.md) |
| Add or change an MCP tool | [design-system](docs/engineering/design-system.md) (tool output conventions), the relevant PRD, skill [`add-mcp-tool`](.github/skills/add-mcp-tool/SKILL.md) |
| Touch login, tokens or the vault | [D04](docs/tdr/D04-nt-hash-vault-per-connection-key.md), [P07](docs/prd/P07-student-login-and-onboarding.md), [security](docs/engineering/security.md) |
| Touch caching or storage | [data-model](docs/engineering/data-model.md), [D05](docs/tdr/D05-postgres-storage-and-search.md), [D06](docs/tdr/D06-shared-file-cache-access-rule.md) |
| Run anything against the real CMS | skill [`live-cms-testing`](.github/skills/live-cms-testing/SKILL.md) |
| Make a product or technical decision | skill [`write-prd-tdr`](.github/skills/write-prd-tdr/SKILL.md) |
| Open a pull request | skill [`open-pr`](.github/skills/open-pr/SKILL.md), which runs [`pre-pr-security-check`](.github/skills/pre-pr-security-check/SKILL.md) |

## Non-negotiable rules

1. **Read-only toward the CMS.** Every outgoing CMS request goes through the allow-list ([D08](docs/tdr/D08-read-only-request-allow-list.md)). Never add a form submit, a "seen" call (`senddata1`), a rating call (`Goajax2`), a chat post or delete, or a SignalR connection. If a feature seems to need one, stop and write a TDR.
2. **Never retry a 401.** A 401 from the CMS means the password is wrong or changed. Retrying can lock the student's university (Active Directory) account. Mark the vault entry invalid and return a clear message.
3. **No personal data in the repo.** No student IDs, real names, real CMS HTML, screenshots of real pages, credentials, tokens or hashes. Test fixtures are synthetic and use fake names. Course IDs, season IDs (for example season `70`, course `2617`) and public URL patterns are fine.
4. **Secrets never leave memory in plain form.** Passwords, NT hashes, vault keys, OAuth tokens and CMS cookies never go into logs, error messages, tool output, exceptions, test snapshots or backups.
5. **Per-user isolation.** Every tool call runs with the calling student's context. Per-user data is keyed by user. Shared file content is only returned if the file's link appeared in a course page fetched with the caller's own CMS session ([D06](docs/tdr/D06-shared-file-cache-access-rule.md)).
6. **Only the web process talks to the CMS.** The worker processes bytes that were already downloaded. It never sees credentials, keys or CMS sessions ([D09](docs/tdr/D09-web-owns-cms-worker-has-no-credentials.md)). Proposed exception: the `notifier` process of [D18](docs/tdr/D18-opt-in-notifications-key-and-background-checks.md), only once D18 is accepted.
7. **No background polling of the CMS.** The server only contacts the CMS while serving a student's request, or for a short bounded time after it to load the course they opened ([D10](docs/tdr/D10-on-demand-announcement-tracking.md), [T163](docs/tasks/T163-load-course-on-open.md)). Proposed exception: scheduled checks for students who opt in to Telegram notifications ([D18](docs/tdr/D18-opt-in-notifications-key-and-background-checks.md)), only once D18 is accepted.
8. **Docs agree with code.** If you change behaviour that a PRD, TDR or engineering doc describes, update that doc in the same PR. If you change a decision, write a new TDR that supersedes the old one; don't silently rewrite an accepted TDR.

## Local credentials

- Live tests use the developer's own CMS account from environment variables (see [dev-setup](docs/engineering/dev-setup.md)). Never print them, echo them, or write them to a file inside the repo.
- Don't read credential files outside the repo unless the task explicitly needs a live test, and never copy their contents anywhere.

## Working style

- Delivery is by pull request into `main`. **One task per PR**, on a branch named `task/TXXX-short-slug` ([`open-pr`](.github/skills/open-pr/SKILL.md)).
- Never put an assumption in a task. If the docs don't decide something, add it to the task's open questions, ask, and keep the task `Blocked` until it is answered.
- Every task has a GitHub issue (`issue:` in its front matter) in the private [MCP GIU project](https://github.com/users/pierreofficial/projects/4). **Source of truth:** the task file holds the details (What, Why, How, criteria, questions and answers); the issue holds the user story, summary, status (the project `Status` field) and PR link. Keep the project `Status` equal to the task's `status:` whenever you change it; `Done` is set automatically when the PR merges. Every PR body contains `Closes #<issue>`. Commands: [tasks README](docs/tasks/README.md#github-issues-and-project).
- Commit messages: imperative, short subject line; explain the why in the body.
- Python 3.12, `uv`, `pytest`, Docker. Run the tests inside the Docker image when LibreOffice is involved.
- Keep parsers small and isolated (one module per CMS page). Each parser checks that the elements it expects exist and fails loudly if they don't.
- Prefer the simplest thing that meets the PRD. Don't add features that no PRD asks for.

## Repository layout

```
README.md            project summary
AGENTS.md            this file
docs/prd/            product requirements (P01, P02, ...)
docs/tdr/            technical decision records (D01, D02, ...; D = Decision)
docs/engineering/    architecture, CMS reference, data model, security, design system,
                     testing, operations, roadmap, dev setup
docs/tasks/          tasks (T001, T002, ...) and README.md with one line per task
.github/skills/      agent skills (SKILL.md per folder)
.github/workflows/   CI (GitHub Actions)
pyproject.toml       uv project (Python 3.12); uv.lock pins the dependencies
src/giu_cms_mcp/     the application package
tests/               pytest tests (unit/, integration/, live/) and synthetic fixtures/
Dockerfile           one image (app + headless LibreOffice) for the web and worker processes
docker-compose.yml   local development: the app (web and worker) and Postgres; values from a git-ignored .env (template: .env.example)
```

The code layout is in [architecture](docs/engineering/architecture.md#planned-code-layout).
