# Documentation index

This folder holds everything we know and have decided about `mcp-giu` before and during the build.

| Folder | What goes there | Question it answers |
|---|---|---|
| [`prd/`](prd/) | Product requirements documents (PRDs), numbered `P01`, `P02`, ... | *What* do we build, for whom, and how do we know it works? |
| [`tdr/`](tdr/) | Technical decision records (TDRs), numbered `D01`, `D02`, ... (D = Decision) | *How* do we build it, and why this way and not another? |
| [`engineering/`](engineering/) | Living engineering docs | How does the system fit together, and how do we work on it? |
| [`brand/`](brand/) | The [brand guidelines](brand/brand-guidelines.md): logo, co-brand with GIU, colour and type | How does the product look, and how may the GIU co-brand be used? |
| [`tasks/`](tasks/) | Focused units of work, numbered `T001`, `T002`, ... | *What exactly* do we build next, and when is it done? |

Decision records use the `D` prefix so their IDs never clash with task IDs (`TXXX`).

## Product requirements (PRDs)

| ID | Title | Status |
|---|---|---|
| [P01](prd/P01-product-overview.md) | Product overview | Approved |
| [P02](prd/P02-courses-and-content.md) | Courses and content | Approved |
| [P03](prd/P03-announcements-notifications.md) | Announcements and notifications | Approved |
| [P04](prd/P04-file-reading.md) | File reading | Approved |
| [P05](prd/P05-search-and-sync.md) | Search and sync | Approved |
| [P06](prd/P06-group-chat.md) | Group chat | Approved |
| [P07](prd/P07-student-login-and-onboarding.md) | Student login and onboarding | Approved |
| [P08](prd/P08-privacy-and-trust.md) | Privacy and trust | Approved |
| [P09](prd/P09-student-archive.md) | Student archive | Approved |
| [P10](prd/P10-file-reading-quality.md) | File reading quality | Approved |
| [P11](prd/P11-student-portal.md) | Student portal | Draft |
| [P12](prd/P12-public-website.md) | Public website | Draft |
| [P13](prd/P13-telegram-notifications.md) | Telegram notifications and password-expiry alerts | Draft |

## Technical decision records (TDRs)

| ID | Title | Status |
|---|---|---|
| [D01](tdr/D01-http-scraping-with-ntlm.md) | HTTP scraping with NTLM | Accepted |
| [D02](tdr/D02-hosted-remote-mcp-as-production.md) | Hosted remote MCP as production | Accepted |
| [D03](tdr/D03-python-fastmcp-streamable-http.md) | Python 3.12, FastMCP and Streamable HTTP | Accepted |
| [D04](tdr/D04-nt-hash-vault-per-connection-key.md) | NT-hash vault with a per-connection key | Accepted (point 8 has an opt-in exception under D18) |
| [D05](tdr/D05-postgres-storage-and-search.md) | Postgres for storage, jobs and search | Accepted |
| [D06](tdr/D06-shared-file-cache-access-rule.md) | Shared file cache with an access rule | Accepted (point 5 superseded by D12) |
| [D07](tdr/D07-hybrid-file-reading-libreoffice.md) | Hybrid file reading with LibreOffice | Accepted |
| [D08](tdr/D08-read-only-request-allow-list.md) | Read-only request allow-list | Accepted |
| [D09](tdr/D09-web-owns-cms-worker-has-no-credentials.md) | Web owns the CMS, worker has no credentials | Accepted (D18 adds a `notifier` process) |
| [D10](tdr/D10-on-demand-announcement-tracking.md) | On-demand announcement tracking | Accepted (D18 adds opt-in background checks) |
| [D11](tdr/D11-hosting-region-and-provider.md) | Hosting region and provider | Accepted (region) / Superseded by D15 (provider) |
| [D12](tdr/D12-keep-originals-render-on-demand.md) | Keep original downloads and render pages on demand | Accepted |
| [D13](tdr/D13-student-archive-import.md) | Student archive imported once into the shared pipeline | Accepted |
| [D14](tdr/D14-compact-complete-file-reading.md) | Compact, complete file reading: measure first, lossless compaction, token-budgeted chunks, worker priority, outline and prompts | Accepted |
| [D15](tdr/D15-azure-container-apps-hosting.md) | Azure Container Apps and Postgres Flexible Server hosting | Accepted |
| [D16](tdr/D16-portal-access.md) | Portal access: vault credentials, GET-only first, read-only postbacks open | Accepted |
| [D17](tdr/D17-static-website-on-azure-static-web-apps.md) | Static website on Azure Static Web Apps with Astro and Starlight | Proposed |
| [D18](tdr/D18-opt-in-notifications-key-and-background-checks.md) | Opt-in notifications key and background checks | Accepted |
| [D19](tdr/D19-course-context-from-file-text.md) | Course context comes from the shared file text at question time | Accepted |

## Engineering docs

| Doc | Contents |
|---|---|
| [architecture.md](engineering/architecture.md) | Components, request flow, data flow, planned code layout |
| [cms-reference.md](engineering/cms-reference.md) | CMS pages, URLs, selectors, PageMethods, allowed and blocked requests, error-page detection |
| [data-model.md](engineering/data-model.md) | Proposed Postgres tables |
| [security.md](engineering/security.md) | Threat model, vault, login protection, allow-list, logging rules, lockout |
| [security-review-T066.md](engineering/security-review-T066.md) | The pre-production security review: findings ranked by severity, evidence, fixes and what is still open |
| [security-review-T111.md](engineering/security-review-T111.md) | The design review of D18 (Telegram notifications and the notifications key): findings, the M14 task that fixes each, and the owner's decisions |
| [design-system.md](engineering/design-system.md) | Login, consent and privacy page UI; public website design rules; MCP tool output conventions |
| [testing.md](engineering/testing.md) | Test layers, fixtures, isolation tests, live smoke tests, reading benchmark, CI |
| [reading-benchmark.md](engineering/reading-benchmark.md) | Measured benchmark results: the reading benchmark baseline, regenerated by the scripts |
| [operations.md](engineering/operations.md) | Environments, deploy, website hosting, monitoring, alerts, backups, kill switch, known risks |
| [roadmap.md](engineering/roadmap.md) | Milestones M1 to M14 with "done when" |
| [dev-setup.md](engineering/dev-setup.md) | Planned development workflow (filled in during M1) |

## Tasks

The plan is split into tasks `T001` to `T127`, listed with their status and GitHub issue in [tasks/README.md](tasks/README.md). Each task has What, Why, How, testable acceptance criteria, blockers and open questions. A task with any open question stays `Blocked` until the question is answered and recorded in the task. Task statuses are defined in the [tasks README](tasks/README.md#statuses).

Each task also has a GitHub issue in the private [MCP GIU project](https://github.com/users/pierreofficial/projects/4), with its milestone, `area:`/`type:` labels and "blocked by" dependencies. The task file holds the details; the issue holds the user story, summary, status and PR link ([source of truth](tasks/README.md#github-issues-and-project)).

## Agent skills

Agent skills live in [`.github/skills/`](../.github/skills/). Each one is a `SKILL.md` with step-by-step instructions for a recurring task:

| Skill | Use it when |
|---|---|
| [`add-cms-parser`](../.github/skills/add-cms-parser/SKILL.md) | Parsing a new CMS page or fixing a parser after an HTML change |
| [`add-mcp-tool`](../.github/skills/add-mcp-tool/SKILL.md) | Adding or changing an MCP tool |
| [`write-prd-tdr`](../.github/skills/write-prd-tdr/SKILL.md) | Writing a new PRD or TDR, or superseding one |
| [`live-cms-testing`](../.github/skills/live-cms-testing/SKILL.md) | Running anything against the real CMS |
| [`pre-pr-security-check`](../.github/skills/pre-pr-security-check/SKILL.md) | Before opening any pull request |
| [`create-task`](../.github/skills/create-task/SKILL.md) | Turning a new requirement into a task |
| [`plan-task`](../.github/skills/plan-task/SKILL.md) | Settling a task's scope, rules and edge cases before implementing it |
| [`implement-task`](../.github/skills/implement-task/SKILL.md) | Implementing a `Ready` task and verifying its acceptance criteria |
| [`review-task`](../.github/skills/review-task/SKILL.md) | Reviewing an implemented task and fixing defects |
| [`open-pr`](../.github/skills/open-pr/SKILL.md) | Opening the pull request for a finished task |
| [`run-task`](../.github/skills/run-task/SKILL.md) | Running a task end to end: plan, implement, review, open the PR |

## How to write a new PRD or TDR

The full procedure is the [`write-prd-tdr`](../.github/skills/write-prd-tdr/SKILL.md) skill. The short version:

1. **Pick the type.** A PRD describes a user-facing capability or product rule. A TDR records one technical choice between real alternatives. If you need both, write both and link them.
2. **Take the next number.** IDs are never reused, even if a document is superseded. PRDs: `P09`, `P10`, ... TDRs: `D12`, `D13`, ... Use two digits.
3. **Name the file** `<ID>-<short-kebab-title>.md`, for example `P09-exam-schedule.md` or `D12-object-storage-for-images.md`.
4. **Copy the template:** [`prd/_template.md`](prd/_template.md) or [`tdr/_template.md`](tdr/_template.md). Fill in every section. Write "None" rather than deleting a section.
5. **Link both ways.** A PRD lists its related TDRs; a TDR lists the PRDs it serves. Update the tables in this index.
6. **Open a PR.** The document starts as `Draft` (PRD) or `Proposed` (TDR) and becomes `Approved`/`Accepted` when the PR is merged with the owner's agreement.

### Statuses

| PRD status | Meaning |
|---|---|
| `Draft` | Being written or discussed. Not yet agreed |
| `Approved` | Agreed. The build follows it |
| `Superseded` | Replaced by a newer PRD (named in the front matter) |
| `Dropped` | Decided not to build |

| TDR status | Meaning |
|---|---|
| `Proposed` | A recommendation, not yet agreed |
| `Open` | The question is known but not decided. Options are listed |
| `Accepted` | Decided. The code follows it |
| `Superseded` | Replaced by a newer TDR (named in the front matter). The old text stays as history |
| `Deprecated` | No longer relevant, without a direct replacement |

### Rules

- Accepted TDRs are history. To change a decision, write a new TDR that supersedes the old one, and set the old one's status to `Superseded by Dxx`. Only fix typos and broken links in place.
- PRDs can be updated in place while the product evolves. Bump `Last updated` and note the change in the PR.
- Never put personal data in any doc: no student IDs, real names, real CMS HTML or credentials. Course and season IDs and public URL patterns are fine.
- Diagrams are Mermaid, with about 12 to 15 nodes at most. Split large diagrams into an overview and details.
