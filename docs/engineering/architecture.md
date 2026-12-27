# Architecture

This describes the system agreed in the [PRDs](../prd/) and [TDRs](../tdr/) and built task by task ([roadmap](roadmap.md)). Update it whenever the code diverges.

## Summary

- One Docker image, run as two processes: **`web`** (MCP endpoint, OAuth, login page, CMS client) and **`worker`** (extraction, OCR, rendering).
- **Postgres** holds users, the encrypted vault, OAuth records, per-user caches, the shared file cache, search indexes, announcement history and the job table ([D05](../tdr/D05-postgres-storage-and-search.md)).
- A **disk volume** holds rendered page and slide images (and downloaded bytes until the worker has processed them).
- Only `web` talks to `cms.giu-uni.de`, through one CMS client with the allow-list, rate limits and no-retry-on-401 ([D08](../tdr/D08-read-only-request-allow-list.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
- Planned for M14 ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [P13](../prd/P13-telegram-notifications.md)): a third process, **`notifier`**, that checks the CMS and the portal on a schedule for students who opt in to Telegram notifications, through the same clients and a rate budget shared with `web`, and sends Telegram messages.
- Hosted in Europe ([D11](../tdr/D11-hosting-region-and-provider.md)) on Azure Container Apps with Postgres Flexible Server and an Azure Files share for the file store ([D15](../tdr/D15-azure-container-apps-hosting.md)). Dev mode runs the same code over stdio with one account from environment variables ([D02](../tdr/D02-hosted-remote-mcp-as-production.md)).

## Component overview

```mermaid
flowchart LR
    client["AI client<br/>Claude web / mobile / desktop,<br/>VS Code, Cursor"]
    subgraph app["giu-cms-mcp (Docker, Europe)"]
        mcp["MCP endpoint /mcp<br/>Streamable HTTP"]
        oauth["OAuth server + login page<br/>/authorize /token /register"]
        tools["tools/<br/>22 MCP tools"]
        cms["cms/ client<br/>sessions, allow-list,<br/>rate limits"]
        portal["portal/ client<br/>allow-list, kill switch"]
        parsers["parsers/"]
        worker["worker process<br/>extract, OCR, render"]
    end
    pg[("Postgres")]
    vol[("Image volume")]
    cmsext["cms.giu-uni.de<br/>HTTPS + NTLM"]
    portalext["portal.giu-uni.de<br/>HTTPS + NTLM"]

    client -->|"HTTPS + OAuth bearer"| mcp
    client -->|"login (browser)"| oauth
    mcp --> tools
    tools --> cms
    cms --> parsers
    cms -->|"GET + 2 chat POSTs"| cmsext
    tools --> portal
    portal --> parsers
    portal -->|"GET only"| portalext
    tools --> pg
    oauth --> pg
    worker --> pg
    worker --> vol
    cms -->|"downloaded bytes"| vol
```

## Modules (inside `web` unless noted)

| Module | Responsibility |
|---|---|
| `web` | Starlette + Uvicorn app: `/mcp` (Streamable HTTP, stateless: no MCP sessions, [T137](../tasks/T137-stateless-mcp.md)), `/authorize`, `/token`, `/register`, login and consent page, disconnect pages, health check; `/privacy` and `/` redirect to the public website ([T107](../tasks/T107-server-links-to-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) |
| `auth/` | The OAuth authorization server: clients, codes and tokens, which carry the per-connection vault key. Maps a bearer token to the user and connection; takes the vault key from the token; decrypts the NT hash in memory ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)) |
| `tools/` | The 26 MCP tools: 13 CMS tools (`search_archive` from M9, `outline` from M10), 6 student portal tools from M11 (`get_my_schedule`, `get_attendance_warnings`, `get_exam_seats`, `get_midterm_results`, `get_pending_evaluations`, `get_portal_service_status`), `get_course_grades`, `get_transcript`, `get_attendance_detail` and `get_previous_semester_grades` from M12, and the Telegram notification tools `telegram_link`, `get_notification_settings` and `set_notification_settings` from M14 ([T115](../tasks/T115-telegram-link-flow.md)); MCP prompts are planned in M10 ([D14](../tdr/D14-compact-complete-file-reading.md)). Every tool is registered with MCP annotations from `tools/annotations.py`: read-only, except `telegram_link` and `set_notification_settings`, which change only GIU MCP's own notification settings ([T109](../tasks/T109-tool-annotations-grades-default.md), [design-system](design-system.md#annotations)). Each call receives a `UserContext` (user, connection, CMS and portal session handles) and nothing else. Grade tools check the student's grade access first ([T093](../tasks/T093-get-midterm-results.md)) |
| `cms/` | Per-user NTLM session pool, the request allow-list, no-retry-on-401, per-user and global rate limits, kill switch, error-page detection |
| `portal/` | M11: the student portal client (`PortalClient`, [T088](../tasks/T088-portal-client.md)), its deny-by-default GET-only allow-list ([T089](../tasks/T089-portal-allow-list.md)) and its own kill switch (`PORTAL_PAUSED`). Uses the student's vault credentials; the portal session lives in the `cms/` session pool |
| `parsers/` | One module per CMS page: home (unseen), all courses, course page, notifications, notification detail, group chat. Each checks the structure it expects |
| `extract/` (worker) | PDF (+OCR), PPTX, DOCX, XLSX, ZIP, Jupyter notebooks, text → text with page/slide markers; OCR of embedded images, without logos and icons ([T074](../tasks/T074-embedded-image-ocr.md), [T164](../tasks/T164-unread-pictures.md)), and of PNG and JPG files, with the same limits |
| `render/` (worker) | PDF page → PNG (PyMuPDF); PPTX → PDF (LibreOffice) → PNG |
| `store/` | Postgres access: users, vault, OAuth, per-user cache, shared file cache with access rule, full-text search, announcement history, jobs |
| `archive/` | M9: imports the owner's archive folder, reads the course mapping, detects new or changed files and queues them for the worker. Runs as a CLI command (`mcp-giu archive import <folder>`) inside the server container, with no web admin page ([T077](../tasks/T077-archive-import.md)). Never talks to the CMS |
| `worker` | Separate process, same image. Takes jobs from the job table (a Postgres notification wakes it, and it looks every second anyway), draws the pages students wait for in a thread of their own, and hourly deletes connections unused for 90 days ([T058](../tasks/T058-vault-expiry-cleanup.md), rows only). **No credentials, no CMS client** ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)) |
| `notify/` (notifier, planned) | M14: `mcp-giu notifier`. Scheduler, unwrap of the opt-in notifications copy, checks through `cms/` and `portal/`, fingerprints, Telegram long polling and sending. No ingress ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)). So far `notify/keys.py`, the keyed hashes for fingerprints and the sent log; the tables and queries are in `store/notifications.py`, the notifier's role in `store/notifier_role.py` ([T113](../tasks/T113-notifications-data-model.md)) |

## Tool call flow

A typical cached-or-fresh read, for example `get_course`.

```mermaid
sequenceDiagram
    participant C as AI client
    participant W as web (tools)
    participant A as auth
    participant S as store (Postgres)
    participant K as cms client
    participant G as cms.giu-uni.de
    C->>W: tools/call get_course (bearer token)
    W->>A: resolve token
    A->>S: token record + vault entry
    A-->>W: UserContext (hash decrypted in memory)
    W->>S: per-user cache lookup
    alt cache fresh and no refresh
        S-->>W: cached course
    else miss or refresh
        W->>K: GET CourseViewStn.aspx?id=&sid=
        K->>K: allow-list, rate limits, kill switch
        K->>G: GET (reused NTLM session)
        G-->>K: HTML
        K-->>W: HTML (error page detected here)
        W->>S: store course, file access, announcement version
    end
    W-->>C: Markdown result (chunked if large)
```

Notes:

- `resolve token` is the bearer gate: the token's subject is the user ID, and its connection ID and key open that connection's vault entry for each request (`auth/vault_source.py`), which also updates `last_used_at` at most once an hour. A revoked, deleted or invalid connection returns `auth_invalid` without a CMS request.
- The session pool keeps one CMS session per student, shared by all their connections ([T056](../tasks/T056-hosted-user-context.md)). If it expired, the CMS client logs in again (about 2.3 s) with the vault entry of the connection that made the request.
- A 401 is never retried. The first one marks all of that student's connections invalid and deletes their vault entries at once, and the pool refuses the student until they reconnect, so concurrent requests send no second login. A successful sign-in on the login page resets the pool for that student.
- In dev mode, `auth` is replaced by a `UserContext` built from environment variables.

## Login flow

How a student connects (details in [P07](../prd/P07-student-login-and-onboarding.md) and [security](security.md)).

```mermaid
sequenceDiagram
    participant C as AI client
    participant B as Student's browser
    participant O as web (OAuth + login page)
    participant L as login limiter
    participant G as cms.giu-uni.de
    participant S as Postgres
    C->>O: POST /register (dynamic client registration)
    C->>B: open /authorize (PKCE)
    B->>O: GET login page
    B->>O: POST username + password
    O->>L: check attempts (username, IP)
    alt over the limit
        O-->>B: "too many attempts, try later" (no CMS request)
    else allowed
        O->>G: one NTLM request (NT hash)
        alt 401
            O-->>B: "wrong username or password"
        else 200
            O->>S: vault entry (hash encrypted with new per-connection key)
            O-->>B: redirect with authorization code
            C->>O: POST /token (code + PKCE verifier)
            O-->>C: access + refresh token (carry the key)
        end
    end
```

## File reading flow

`read_file` / `view_page` ([P04](../prd/P04-file-reading.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)).

```mermaid
sequenceDiagram
    participant C as AI client
    participant W as web
    participant S as Postgres
    participant G as cms.giu-uni.de
    participant V as volume
    participant K as worker
    C->>W: read_file(contentId, pages)
    W->>S: access rule: did this user's page fetch show this file URL?
    alt no access
        W-->>C: not found
    else already extracted
        S-->>W: text for the requested pages
        V-->>W: images of the part's important pages, if drawn
        W-->>C: text and images + "next" pointer
    else not yet extracted
        W->>G: GET /Uploads/... (user's session)
        G-->>W: file bytes
        W->>V: write bytes
        W->>S: queue extraction job
        K->>S: claim job (SKIP LOCKED)
        K->>V: read bytes (original kept)
        K->>S: page text, OCR
        W-->>C: text (waits up to 20 s), or "still processing, retry"
    end
```

The rest of the course is downloaded the same way **after the reply** ([T163](../tasks/T163-load-course-on-open.md)). `loading.py` works out which files of the page aren't stored, downloads them one by one over the student's open session (`cms/background.py`: only while the student has no request of their own running), and queues their extraction behind everything a student waits for. It ends 30 seconds after the student's last call and goes on with the next one. Limits, off switch and log events: [operations](operations.md#course-loading).

Page and slide images come from the kept original, without a CMS request ([D12](../tdr/D12-keep-originals-render-on-demand.md)):

- **Important pages in the background** ([T145](../tasks/T145-lecture-images-with-text.md)). When the worker has no job, `worker/visuals.py` takes one stored file, chooses the pages with a drawing or picture that matters, and draws them. `read_file` attaches the ones that are ready and lists the others. The work is done in a child process (`worker/visual_child.py`) at the lowest CPU priority, in steps short enough that a new job starts almost at once.
- **A new file's first images** ([T149](../tasks/T149-fast-page-images.md)). For a file a student has just opened, the same code (`FirstImages`) draws the first 8 important pages as soon as the text is stored: before the file's OCR, or between two OCR pages.
- **Any other page on demand:** when `view_page` asks for a page with no image yet, `web` queues a `render` job. The **page lane** (`worker/page_lane.py`, [T149](../tasks/T149-fast-page-images.md)), a thread of the worker, takes only these jobs:
  - It takes all queued pages of one document together, up to 16, and draws them in one child process. It keeps the last document's child for a minute and has a spare one started, so a page doesn't wait for a process to start.
  - While it draws, the OCR and image children are paused (`worker/background.py`), because the container has one CPU. A paused child keeps its place, and the pause doesn't count in its time limits.
  - A deck without a PDF yet is converted by LibreOffice in a second thread, so other files' pages are drawn meanwhile.

## Data flow and trust boundaries

```mermaid
flowchart TB
    subgraph secret["Secrets (memory of web only)"]
        pw["Plain password<br/>login request only"]
        key["Vault key<br/>inside the token"]
        hash["NT hash<br/>decrypted per request"]
    end
    subgraph db["Postgres"]
        vault["Vault entry<br/>encrypted hash"]
        peruser["Per-user cache<br/>+ announcement history"]
        shared["Shared file cache<br/>+ access records"]
    end
    ai["Student's AI provider"]
    logs["Logs / metrics"]

    pw -->|"MD4, then discarded"| hash
    hash -->|"encrypt with key"| vault
    key --> hash
    peruser -->|"tool output for that student only"| ai
    shared -->|"only if access record exists"| ai
    db -.->|"never secrets or message contents"| logs
```

- What reaches the AI provider is exactly what the tools return to that student. The provider is chosen by the student ([P08](../prd/P08-privacy-and-trust.md)).
- Secrets (password, hash, key, tokens, CMS cookies) never cross into Postgres in plain form, logs, tool output or the worker.

## Student archive flow

M9 ([P09](../prd/P09-student-archive.md), [D13](../tdr/D13-student-archive-import.md)). The owner's folder is imported once for all students and processed by the same worker pipeline as CMS files. No CMS request and no student credentials are involved.

```mermaid
flowchart LR
    folder["Owner's archive folder"]
    imp["archive import<br/>CLI in the container"]
    vol["Volume<br/>original files"]
    pg[("Postgres<br/>archive entries, page text")]
    wk["worker<br/>extract, OCR, index"]
    tool["search_archive"]
    ai["Student's AI"]

    folder --> imp
    imp --> vol
    imp -->|"new or changed files"| pg
    pg -->|"jobs"| wk
    vol --> wk
    wk -->|"page text, search index"| pg
    pg -->|"hits, CMS duplicates hidden"| tool
    tool -->|"labelled 'may be outdated'"| ai
```

- Re-import at the end of each semester processes only new or changed files ([T078](../tasks/T078-archive-incremental-reimport.md)).
- Folders are mapped to courses, kinds and semesters by `archive-map.yaml` ([T076](../tasks/T076-archive-manifest.md)). Storage: [data-model](data-model.md#student-archive).
- Duplicates of CMS files are hidden at search time ([T080](../tasks/T080-archive-duplicate-hiding.md)). A student sees archive content for their own courses in any season, and thesis and internship material ([T081](../tasks/T081-search-archive-tool.md)).

## Caching

TTLs and scopes are defined in [D05](../tdr/D05-postgres-storage-and-search.md#cache-ttls). Every tool accepts `refresh: true`.

The per-user cache ([T041](../tasks/T041-per-user-cache.md)) stores parsed CMS results in `cache_entries` ([data-model](data-model.md#per-user-cache)), keyed by the calling user's internal ID. A tool reads through `UserContext.cached(key, ttl, adapter, read)`: a fresh entry is returned with its age, otherwise `read` runs and its result is stored (errors are not). With `refresh: true` every cached read of the call goes to the CMS. When a lookup on cached data fails (a course, season or file missing from a cached list or page), the tool reads that page fresh once before reporting not found. Results served from the cache end with the cached line ([design-system](design-system.md)). A cache failure is logged and the call falls back to the CMS.

## Planned code layout

The package folders below exist since [T001](../tasks/T001-project-skeleton.md) (empty for now). The `Dockerfile` and the `mcp-giu web | worker` entry point exist since [T002](../tasks/T002-docker-image.md); the web process serves MCP over Streamable HTTP since [T051](../tasks/T051-streamable-http-server.md) (`web/app.py`). `auth/oauth.py` (the OAuth authorization server provider) and `store/oauth.py` (the `oauth_clients` and `oauth_tokens` tables) are added by [T052](../tasks/T052-oauth-authorization-server.md); `auth/client_auth.py` (client authentication at `/token` and `/revoke` against hashed client secrets) comes with migration `0009`. `docker-compose.yml` and `.env.example` exist since [T003](../tasks/T003-docker-compose-dev.md). `config.py` is added by [T006](../tasks/T006-config-and-secret-types.md). `store/db.py` (the SQLAlchemy Core engine) and `store/migrations/` (Alembic) are added by [T004](../tasks/T004-database-access-and-migrations.md). `user_context.py` and `cms/session_pool.py` are added by [T009](../tasks/T009-user-context-session-pool.md). `cms/rate_limiter.py` (the per-user rate limiter) is added by [T010](../tasks/T010-per-user-rate-limiter.md). `cms/error_page.py` (error-page detection) is added by [T014](../tasks/T014-error-page-detection.md). `store/jobs.py` (the `jobs` table), `worker/loop.py` (the job loop) and `worker/settings.py` (the worker's `DATABASE_URL`-only settings) are added by [T027](../tasks/T027-job-table-and-worker.md). `store/files.py` (the `files` and `file_pages` tables) and `store/volume.py` (the shared file store volume) are added by [T028](../tasks/T028-file-store-tables.md). `extract/__init__.py` (the extractor registry: `EXTRACTORS`, `extractor_for`, `extract_file`), `extract/base.py` (`Page`, `ExtractError`), `extract/pdf.py` (PDF text per page with PyMuPDF), `worker/extract.py` (the `extract` job handler) and `worker/errors.py` (`JobError`, safe job errors) are added by [T030](../tasks/T030-pdf-text-extraction.md). `extract/ocr.py` (OCR of pages with no text layer with `rapidocr-onnxruntime`) and `worker/ocr.py` (the `ocr` job handler, which runs OCR in a child process stopped after 5 minutes per file; since [T101](../tasks/T101-worker-priority-chunked-ocr.md) a file's OCR batches share one child, kept until a batch of another file, a failure or an idle worker) are added by [T031](../tasks/T031-pdf-ocr.md); `extract/models/` (the OCR models) and `extract/ocr_models.py` (their SHA-256 check, run when `extract/ocr.py` is imported) are added by [T155](../tasks/T155-ocr-models.md); each later file type adds one `extract/` module and one `EXTRACTORS` entry (`extract/text.py` for code, `.txt` and `.csv` files and `extract/image.py` for PNG and JPG files are added by [T035](../tasks/T035-plain-text-and-image-files.md); `extract/zip.py` for ZIP listings and inner files, and `limits.py` with the 100 MB file size limit shared with the download, are added by [T036](../tasks/T036-zip-inner-files.md); `extract/embedded.py`, which selects large embedded images and lays out their OCR'd text, is added by [T074](../tasks/T074-embedded-image-ocr.md), whose images the `ocr` job reads after the pages with no text layer, within the same 5-minute limit), and each new job kind adds one entry to `job_handlers()` in `worker/loop.py`. `store/download.py` (downloading a course file into the shared store and queuing its extraction) is added by [T029](../tasks/T029-file-download-in-web.md). `server.py` (the MCP server, shared by dev and hosted mode) and `dev.py` (stdio dev mode, `mcp-giu stdio`) are added by [T011](../tasks/T011-stdio-dev-mode.md). `logs.py` (JSON logs without secrets) is added by [T061](../tasks/T061-structured-logging.md). `store/cache.py` (the `cache_entries` table, TTLs and keys) is added by [T041](../tasks/T041-per-user-cache.md). `store/announcements.py` (the `announcement_versions` table) and `announcement_diff.py` (the readable announcements diff) are added by [T045](../tasks/T045-announcement-change-tracking.md). The modules listed in each folder are indicative; a task that changes the layout must update this section. `portal/allow_list.py` (the student portal gate) is added by [T089](../tasks/T089-portal-allow-list.md); `portal/client.py` (`PortalClient`) and `portal/kill_switch.py` (the portal's own switch) by [T088](../tasks/T088-portal-client.md), which also keeps each student's portal session in `cms/session_pool.py` ([cms-reference](cms-reference.md#student-portal-client-and-session)).

```
pyproject.toml  uv project (Python 3.12), dependencies, pytest settings, the mcp-giu script
uv.lock         locked dependency versions
src/giu_cms_mcp/
  __main__.py   entry point: mcp-giu web | worker | stdio | migrate | archive import <folder>, and mcp-giu kill-switch [--portal | --images] on | off | status
  server.py     the MCP server (MCPServer, the mcp 2.x FastMCP): session pool, UserContext per call
  dev.py        stdio dev mode: one account from GIU_USERNAME and GIU_PASSWORD, no network port
  kill_switch_cli.py  the operator command that flips the kill switch
  web/          app factory, routes (/mcp, OAuth, login, privacy redirect, health at /healthz in health.py, brand icons at the root in icons.py), client IP behind proxies (client_ip.py), /register limit (rate_limit.py), log of refused /mcp requests (refusal_log.py)
  auth/         OAuth provider (oauth.py), NT-hash vault (vault.py), login attempt limiter (login_limiter.py), token → UserContext
  tools/        one module per tool group (courses, announcements, notifications, chat, files, search, archive; portal: schedule, attendance_warnings, exam_seats, grades, evaluations, portal_service_status), plus output (shared Markdown, ID, chunk-footer and error helpers), course_arg (resolves a tool's `course` argument) and notification_links (links notifications to their course week and item)
  cms/          client, session pool (also holds each student's portal session), allow-list, rate limiter, kill switch, error-page detection
  portal/       student portal (M11): allow-list (T089), client (PortalClient: NTLM, bootstrap, User-Agent, closed-service detection; T088), kill switch (PORTAL_PAUSED)
  parsers/      home, all_courses, course_page, notifications, notification, chat; portal: portal_schedule, attendance_warnings, exam_seats, midterm_results, portal_evaluations, portal_service
  extract/      registry (__init__), base (Page), markdown (shared table helper), pdf, tables (tables drawn with lines in a PDF), ocr, ocr_models (checks models/, the OCR models), embedded (large-image OCR), pptx, docx, equations (PowerPoint and Word), xlsx, zip, notebook, text
  render/       pdf_page, pptx_slide
  archive/      import, course mapping, change detection (M9)
  store/        db, migrations, migrate (and app_role, the DML-only app login), cache, files, volume, download, search, announcements, jobs, settings, usage (totals for the owner's dashboard)
  worker/       job loop and handlers (extract, ocr), reextract (older files, when idle), errors, settings (DATABASE_URL only, refuses GIU_* variables)
  loading.py    loads the rest of an opened course after the reply (T163)
  config.py     settings (env vars, including the CMS_PAUSED and PORTAL_PAUSED kill switch overrides and PORTAL_USER_AGENT)
  logs.py       JSON log lines (configure_logging), secrets scrubbed
  user_context.py  UserContext: the calling user and their CMS and portal sessions (cms_get, portal_get)
  announcement_diff.py  readable diff between two announcements versions (Markdown, tables per row)
tests/
  fixtures/     synthetic HTML and generated files (no real data)
  unit/ integration/ live/
Dockerfile      one image: Python 3.12, the app, headless LibreOffice; runs web or worker
.dockerignore   allow-list; keeps .env files and everything else out of the image
docker-compose.yml  development only: the app image (web and worker, sharing the file store volume) and Postgres (named volumes), configured from .env
.env.example    template for the git-ignored .env (no values)
```
