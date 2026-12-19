# Documentation index

This folder holds everything we know and have decided about `mcp-giu` before and during the build.

| Folder | What goes there | Question it answers |
|---|---|---|
| [`prd/`](prd/) | Product requirements documents (PRDs), numbered `P01`, `P02`, ... | *What* do we build, for whom, and how do we know it works? |
| [`tdr/`](tdr/) | Technical decision records (TDRs), numbered `T01`, `T02`, ... | *How* do we build it, and why this way and not another? |
| [`engineering/`](engineering/) | Living engineering docs | How does the system fit together, and how do we work on it? |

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

## Technical decision records (TDRs)

| ID | Title | Status |
|---|---|---|
| [T01](tdr/T01-http-scraping-with-ntlm.md) | HTTP scraping with NTLM | Accepted |
| [T02](tdr/T02-hosted-remote-mcp-as-production.md) | Hosted remote MCP as production | Accepted |
| [T03](tdr/T03-python-fastmcp-streamable-http.md) | Python 3.12, FastMCP and Streamable HTTP | Accepted |
| [T04](tdr/T04-nt-hash-vault-per-connection-key.md) | NT-hash vault with a per-connection key | Accepted |
| [T05](tdr/T05-postgres-storage-and-search.md) | Postgres for storage, jobs and search | Accepted |
| [T06](tdr/T06-shared-file-cache-access-rule.md) | Shared file cache with an access rule | Accepted |
| [T07](tdr/T07-hybrid-file-reading-libreoffice.md) | Hybrid file reading with LibreOffice | Accepted |
| [T08](tdr/T08-read-only-request-allow-list.md) | Read-only request allow-list | Accepted |
| [T09](tdr/T09-web-owns-cms-worker-has-no-credentials.md) | Web owns the CMS, worker has no credentials | Accepted |
| [T10](tdr/T10-on-demand-announcement-tracking.md) | On-demand announcement tracking | Accepted |
| [T11](tdr/T11-hosting-region-and-provider.md) | Hosting region and provider | Accepted (region) / Open (provider) |

## Engineering docs

| Doc | Contents |
|---|---|
| [architecture.md](engineering/architecture.md) | Components, request flow, data flow, planned code layout |
| [cms-reference.md](engineering/cms-reference.md) | CMS pages, URLs, selectors, PageMethods, allowed and blocked requests, error-page detection |
| [data-model.md](engineering/data-model.md) | Proposed Postgres tables |
| [security.md](engineering/security.md) | Threat model, vault, login protection, allow-list, logging rules, lockout |
| [design-system.md](engineering/design-system.md) | Login, consent and privacy page UI; MCP tool output conventions |
| [testing.md](engineering/testing.md) | Test layers, fixtures, isolation tests, live smoke tests, CI |
| [operations.md](engineering/operations.md) | Environments, deploy, monitoring, alerts, backups, kill switch, known risks |
| [roadmap.md](engineering/roadmap.md) | Milestones M1 to M8 with "done when" |
| [dev-setup.md](engineering/dev-setup.md) | Planned development workflow (filled in during M1) |

## Agent skills

Agent skills live in [`.github/skills/`](../.github/skills/). Each one is a `SKILL.md` with step-by-step instructions for a recurring task:

| Skill | Use it when |
|---|---|
| [`add-cms-parser`](../.github/skills/add-cms-parser/SKILL.md) | Parsing a new CMS page or fixing a parser after an HTML change |
| [`add-mcp-tool`](../.github/skills/add-mcp-tool/SKILL.md) | Adding or changing an MCP tool |
| [`write-prd-tdr`](../.github/skills/write-prd-tdr/SKILL.md) | Writing a new PRD or TDR, or superseding one |
| [`live-cms-testing`](../.github/skills/live-cms-testing/SKILL.md) | Running anything against the real CMS |
| [`pre-pr-security-check`](../.github/skills/pre-pr-security-check/SKILL.md) | Before opening any pull request |

## How to write a new PRD or TDR

The full procedure is the [`write-prd-tdr`](../.github/skills/write-prd-tdr/SKILL.md) skill. The short version:

1. **Pick the type.** A PRD describes a user-facing capability or product rule. A TDR records one technical choice between real alternatives. If you need both, write both and link them.
2. **Take the next number.** IDs are never reused, even if a document is superseded. PRDs: `P09`, `P10`, ... TDRs: `T12`, `T13`, ... Use two digits.
3. **Name the file** `<ID>-<short-kebab-title>.md`, for example `P09-exam-schedule.md` or `T12-object-storage-for-images.md`.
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

- Accepted TDRs are history. To change a decision, write a new TDR that supersedes the old one, and set the old one's status to `Superseded by Txx`. Only fix typos and broken links in place.
- PRDs can be updated in place while the product evolves. Bump `Last updated` and note the change in the PR.
- Never put personal data in any doc: no student IDs, real names, real CMS HTML or credentials. Course and season IDs and public URL patterns are fine.
- Diagrams are Mermaid, with about 12 to 15 nodes at most. Split large diagrams into an overview and details.
