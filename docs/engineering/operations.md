# Operations

How the service is deployed, run and watched. Most of this is built in M7 and M8 ([roadmap](roadmap.md)). Decisions: [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md).

## Environments

| Environment | Where | Accounts | Purpose |
|---|---|---|---|
| `dev` | Developer machine, Docker Desktop, `docker compose` (app + Postgres) | Developer's own CMS account via env vars, stdio dev mode | Building and testing ([dev-setup](dev-setup.md)) |
| `staging` | Hosting provider, Europe | Test accounts | Same image as production; full OAuth flow from Claude web |
| `production` | Hosting provider, Europe | All GIU students (beta group first) | The public service |

## Hosting

- **Region:** Europe (decided). Verified on 2026-12-19: about 300 ms to the CMS from Amsterdam, Germany and Finland ([D11](../tdr/D11-hosting-region-and-provider.md)).
- **Provider: open.** Options: a small VPS (for example Hetzner) with `docker compose` (cheapest, more manual), or a managed container platform (for example Fly.io, Railway, Azure Container Apps) with managed Postgres (easier, a bit more expensive). Decide before M7.
- **Domain: open.** Own domain with automatic TLS (Caddy or the provider's). Decide before M8.
- **Scale:** start with one `web` and one `worker` container. OCR and rendering run only in the worker, so they never slow down tool calls.
- **Cost:** roughly 5–20 USD a month at launch (one small VM or container app plus Postgres). Students' AI usage is on their own AI accounts.

## Deployment

```mermaid
flowchart LR
    PR[PR merged to main] --> CI[GitHub Actions: test + build image]
    CI --> STG[Deploy to staging]
    TAG[Release tag] --> PROD[Deploy to production]
    CI -.same image.-> PROD
```

- GitHub Actions builds the image on each merge and deploys to staging.
- Production deploys by tag.
- Database migrations run before the new version starts (tool to choose in M1).
- Secrets (server signing keys, HMAC key, database URL) come from the provider's secret store; never in the repo or the image.

## Monitoring

| Signal | How |
|---|---|
| Health | [`GET /healthz`](#health-endpoint) on the web process: process up, Postgres reachable. Not yet: worker heartbeat. Proposed: a separate CMS reachability check that doesn't log in |
| Errors | Error tracking (tool to choose in M7), with the same scrubbing as the [logging rules](security.md#logging-rules) |
| Metrics | Request counts and latency per tool; CMS requests per second (global and per user); cache hit rate; job queue length and age; login attempts and blocks |
| Alerts | CMS errors spike; 401s spike; [parser breakage](#parser-breakage); blocked request attempted (always a bug); job queue stuck |
| Logs | JSON lines on stderr, without passwords, hashes, tokens or message contents ([security](security.md#logging-rules)). Events to watch: `cms_request_blocked`, `cms_layout_changed`, `cms_auth_rejected`, `job_failed`, `kill_switch_on` |

### Health endpoint

`GET /healthz` on the web process (port `WEB_PORT`), for monitoring and the platform's probes (T063):

- `200` with `{"status": "ok"}`: the process is up and Postgres answered `SELECT 1` within 2 seconds.
- `503` with `{"status": "unavailable"}`: Postgres failed or didn't answer in time. The log line `health_database_down` holds the exception type only.
- No token needed, no CMS request, no credentials or vault key read. The body holds no version, host name or error text, and the response is `Cache-Control: no-store`. `HEAD` works too.
- The Host header isn't checked on this path (only `/mcp` checks it), so a probe can call the container's own address.
- At most one database check runs at a time. While one waits on a database that doesn't answer, other requests get `503` at once.

Probes (Azure Container Apps, set up by the deployment task):

- **Readiness and startup:** HTTP GET `/healthz` on `WEB_PORT`, with a timeout of 3 seconds or more (the check waits up to 2).
- **Liveness:** a TCP probe on `WEB_PORT`. A database outage makes `/healthz` answer `503`; as a liveness probe it would restart every replica without fixing anything. If `/healthz` is used for liveness, give it a high failure threshold.

## Parser breakage

The CMS can change its HTML without notice.

- Each parser checks that the elements it expects exist ([cms-reference](cms-reference.md)). If not, it raises `LayoutChanged`.
- The tool returns the `layout_changed` error ([design-system](design-system.md#errors)) instead of empty results, and an alert fires with the page type (not the HTML, not the user).
- Fix: describe the change, write a new synthetic fixture, update the parser ([add-cms-parser skill](../../.github/skills/add-cms-parser/SKILL.md)), ship through a PR.
- Cached good data for other pages keeps working.

## Rate limits

- **Per-user** rate limit and a **global** cap on requests per second toward the CMS. Per user: 30 requests per minute with a burst of 10 (decided 2026-12-19), enforced in the session pool since [T010](../tasks/T010-per-user-rate-limiter.md) ([cms-reference](cms-reference.md#politeness)); a request over the limit returns `rate_limited`. The global cap is set in M7, starting conservatively.
- One reused CMS session per student (a fresh login costs about 2.3 s).
- The shared file cache means each lecture file is downloaded and processed once.

## Kill switch

One setting pauses **all** CMS traffic, for example if the university asks.

- Stored as the `cms_paused` row of the `settings` table ([data-model](data-model.md#settings)), with an environment variable override (`CMS_PAUSED`) so it works even if the database is unhealthy.
- While on: no CMS request leaves the server, including logins. The CMS client checks the switch before every request, each NTLM handshake leg and each redirect hop included ([T060](../tasks/T060-kill-switch.md)). Tools return `cms_paused` ("The service is paused for now and isn't contacting the CMS. Try again later."); cached data may still be served (proposed). The login page shows "This service is paused" ([T053](../tasks/T053-login-page.md)).
- Turning it on is logged and alerts the maintainers.
- Test it on staging before launch.

### Flipping it

Run the command where `DATABASE_URL` is set, for example in the app image (in production, the same command in the provider's app container):

```sh
docker compose run --rm app mcp-giu kill-switch on      # pause all CMS traffic
docker compose run --rm app mcp-giu kill-switch status  # on or off, and since when
docker compose run --rm app mcp-giu kill-switch off     # resume
```

- The worker never contacts the CMS ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)), so only the web process and dev mode check the switch. They read the setting at most once a second, so a change takes effect within about a second, without a restart. Requests already in flight finish.
- Without the command, the same in SQL: `UPDATE settings SET value = 'true', updated_at = now() WHERE key = 'cms_paused';` (`'false'` to resume).
- If the database is unhealthy: set `CMS_PAUSED=1` for the web process and restart it. The variable can only force the switch on; while it is set, the process stays paused whatever the database says. Unset it and restart to resume. If a process can't read the setting, it keeps the last value it read (off if it never read one) and tries again every 10 seconds.

### Log events

| Event | When |
|---|---|
| `kill_switch_set` | The command turned the switch on (warning) or off (info). Field `paused` |
| `kill_switch_on` | A process saw the switch turn on, or started with `CMS_PAUSED` set (warning). Field `source`: `database` or `environment` |
| `kill_switch_off` | A process saw the switch turn off (info) |
| `cms_request_paused` | A CMS request was refused while the switch was on (info). Fields `method` and `path`, no query string |
| `kill_switch_read_failed`, `kill_switch_read_recovered` | A process couldn't read the setting (warning, once until it recovers), then could again (info) |

## Backups

- Daily Postgres backup. Vault entries in backups stay useless without the students' tokens.
- Retention (proposed): 7 daily backups. Restores are tested on staging before launch.
- The rendered-image volume is not backed up; it can be regenerated from the files.
- A student's deletion request removes their rows from the live database; backups age out within the retention window, which the privacy page states.

## Student archive import

M9 ([P09](../prd/P09-student-archive.md), [D13](../tdr/D13-student-archive-import.md)).

- The owner imports the archive folder once and re-imports it at the end of each semester; a re-import processes only new or changed files ([T078](../tasks/T078-archive-incremental-reimport.md)).
- There is no web admin page and no MCP tool: the import is a CLI command the operator runs inside the server container ([T077](../tasks/T077-archive-import.md)). It makes no CMS request and reads no CMS credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
- Before importing, the owner removes personal data (names, IDs, grades) from the folder. The importer doesn't scan file contents.
- Archive files are on the same volume as CMS originals and covered by the same backup rules.

Steps:

1. Write `archive-map.yaml` at the root of the folder (see below).
2. Copy the folder onto the server, then run the import in a one-off `app` container with the folder mounted read-only. It uses the `app` image, `DATABASE_URL` and the `filestore` volume; never run it in the `worker`, which refuses `GIU_*` variables:

   ```sh
   docker compose run --rm -v "/srv/archive/2026-12:/archive:ro" app mcp-giu archive import /archive
   ```

   Add `-e GIU_ARCHIVE_MAX_GB=20` to change the size limit (decimal GB, default `10`).
3. Read the report. Exit code 0 means the import ran; 1 means it was refused and nothing was stored or removed, with the reason on stderr: an invalid or missing `archive-map.yaml` (the map errors), a path that isn't a folder, a folder over the limit (`The folder holds 12.34 GB (12340000000 bytes) in 812 files, over the import limit of 10.00 GB ...`), a bad deletion limit, or a re-import over the deletion limits that wasn't confirmed (see below).
4. Fix any unmapped folders or skipped files, and run the import again. Already-imported files are reported as unchanged and not processed again.
5. Watch disk use after each import ([monitoring](#monitoring)); the worker processes the queued `extract` jobs.

To re-import at the end of a semester ([T078](../tasks/T078-archive-incremental-reimport.md)), update the folder on the server (add, replace, move or delete files, and update `archive-map.yaml` for new top-level folders), then:

1. Copy the **whole** folder: a file missing from it is deleted from the service, with its text, page images and original.
2. Run a dry run first. It prints the full plan (new, changed, moved, unchanged, removed, kept and skipped paths, and how many entries would be deleted) and changes nothing: nothing is stored, removed or queued, and the file store isn't touched.

   ```sh
   docker compose run --rm -v "/srv/archive/2026-12:/archive:ro" app mcp-giu archive import --dry-run /archive
   ```

3. If the plan is right, run the same command without `--dry-run`. If it would delete more than **20% of the existing archive entries or more than 50 files**, the import stops before changing anything and prints the plan with the counts (`The import would delete 64 of 410 archive entries (15.6%): 60 no longer in the folder and 4 old versions of changed files.`). Deletions are the removed paths **and** the old versions of changed files, since both lose their text, images and original; a folder copied with emptied or damaged files counts as much as a missing one.
   - On a terminal (`docker compose run` gives one by default) it asks `Delete them and import? [y/N]`. Only `y` or `yes` goes on; anything else exits with 1 and changes nothing.
   - Without a terminal (a script, `docker compose run -T`, input piped in) it exits with 1 and changes nothing, unless `--yes` (`-y`) is given.
   - The limits are `--max-delete-percent` (0 to 100, default `20`) and `--max-delete-files` (a whole number, default `50`; `0` asks before any deletion), or `-e GIU_ARCHIVE_MAX_DELETE_PERCENT=...` and `-e GIU_ARCHIVE_MAX_DELETE_FILES=...` on the `app` container; a flag wins over its variable. Confirmation is needed when either limit is exceeded.
4. Read the report as above.

A first import deletes nothing, so it never asks.

What the import does, in order: it checks the map, walks the folder (links are skipped, not followed), adds up the size of every file and refuses the folder if it is over the limit, then hashes each mapped file of an accepted type (SHA-256) and compares it with the archive entries already imported:

- **Unchanged** (same path, same content): nothing is stored or queued. If the map now gives its folder another course, kind or semester, the entry gets the new labels.
- **Moved** (content already imported at a path no longer in the folder): the entry keeps its id, file and processed pages; only its path and labels change. Nothing is processed again.
- **New** (content not seen at a path that is gone): the original is stored once as `originals/<sha256>.<ext>` on the file store, the archive entry is recorded with the course, kind and year or semester, and one `extract` job is queued per new content. Identical files share one stored original and one job.
- **Changed** (same path, other content): the old version is removed (as below), then the file is imported as new.
- **Removed** (an imported path no longer in the folder): its entry is deleted and, when no other path or CMS file has the same content, its file row, jobs, page text, page images and original ([T075](../tasks/T075-archive-storage.md) Q2).

New files are imported before old versions are removed, so content that is still in the folder under another path is kept and not processed again. Entries are never removed for a file that is still in the folder but could not be read, or whose top-level folder was dropped from `archive-map.yaml`: the report lists the latter under "Kept"; delete the files from the folder to remove them. A file the store could not delete (a volume error) is listed under "Could not be deleted from the file store"; its rows are gone, so delete the listed paths from the `filestore` volume by hand.

Accepted types are those of CMS file reading ([P04](../prd/P04-file-reading.md)): PDF, PPTX, DOCX, XLSX, plain text and code, images and ZIP. Lecture notes and semester content that also exist on the CMS are imported too; [T080](../tasks/T080-archive-duplicate-hiding.md) hides the duplicates.

The report:

```text
Archive import of /data/archive/2026-12
Folder size: 1.20 GB (1200000000 bytes) in 410 files (limit 10.00 GB (10000000000 bytes))
Queued for processing: 14
New: 12 (11 queued for processing, 1 with content already stored)
  CSEN 401 Exams/2026/final.pdf (exam, CSEN 401, Fall 2026)
  ...
Changed, old version removed: 3 (3 queued for processing, 0 with content already stored)
  CSEN 401 Exams/2025/makeup.pdf (exam, CSEN 401, Spring 2025)
  ...
Moved, not processed again: 2
  CSEN 401 Exams/final 2025.pdf -> CSEN 401 Exams/2025/final.pdf (exam, CSEN 401, Spring 2025)
  ...
Unchanged, not processed again: 381
  CSEN 401 Exams/2025/midterm.pdf
  CSEN 402 Quizzes/quiz1.pdf [labels updated: quiz, CSEN 402, Fall 2024]
  ...
Removed, no longer in the folder: 4
  CSEN 401 Exams/2024/draft.pdf
  CSEN 401 Exams/copy of final.pdf [content kept: another path has it]
  ...
Kept, folder no longer in archive-map.yaml: 1
  Old Notes/week1.pdf
Could not be deleted from the file store: 1
  pages/812/3.png
Skipped: 6
  CSEN 401 Exams/recording.mp4: unsupported file type
  ...
Unmapped files (folder not in archive-map.yaml, skipped): 7
  ...
```

The first import lists every file as new. Files with content already stored are new or changed entries whose bytes were already on the volume (a copy elsewhere in the folder, or the same file from the CMS); they queue no job. The "Kept" and "Could not be deleted" sections appear only when they have paths.

### The mapping file `archive-map.yaml`

The owner writes it at the root of the archive folder ([T076](../tasks/T076-archive-manifest.md)). Each key is the exact name of a top-level folder; every file inside that folder, at any depth, gets that folder's labels:

```yaml
CSEN 401 Exams:
  course: CSEN 401        # course code as shown by list_courses, not a courseId
  kind: exam              # exam, quiz, notes, course_material, thesis or internship
  semester: Spring 2025   # optional; files without one are "semester unknown"
CSEN 401 Quizzes:
  course: CSEN 401
  kind: quiz
Bachelor Thesis:
  kind: thesis            # thesis and internship have no course
```

- Folder names match exactly, case included. A folder that isn't in the file, and a file directly at the root, is skipped and listed in the import report as unmapped; nothing is guessed from names. Map entries that match no folder are listed too, since they are usually a misspelt name.
- An invalid file stops the import before anything is stored, with one line per bad entry naming its folder (unknown kind or field, missing or extra `course`, a key given twice, and so on). Quote a folder name that YAML would read as a number, for example `"2025":`.
- Code: `giu_cms_mcp.archive.mapping` (`load_archive_map`, `ArchiveMap.lookup`, `ArchiveMap.map_paths`).

## Incident basics

| Situation | First action |
|---|---|
| The university asks us to stop | Turn on the kill switch: `mcp-giu kill-switch on` ([Flipping it](#flipping-it)) |
| 401 spike | Check whether the CMS changed its login; the no-retry rule already limits lockouts |
| Suspected secret leak | Rotate server keys; revoke all tokens (students reconnect); assess what leaked |
| Parser breakage | See [Parser breakage](#parser-breakage) |
| CMS down | Nothing to do; tools return `cms_unavailable` |

## Known risks

From the plan. Only the beta will tell.

| Risk | Mitigation |
|---|---|
| The CMS may slow down or block one IP serving hundreds of students (only 10 logins were tested) | Global request cap, shared file cache, one reused session per user, beta before the public launch |
| The university notices the traffic and blocks the server or objects. **Decided: IT is not contacted**, so there is no prior approval (accepted risk) | Kill switch, polite rate limits, read-only allow-list, small beta first |
| The CMS changes its HTML | Parser checks and alerts, synthetic fixtures make fixes quick |
| The volume grows, because original downloads are kept ([D12](../tdr/D12-keep-originals-render-on-demand.md)) | Monitor disk use; move files to object storage when needed ([D05](../tdr/D05-postgres-storage-and-search.md#open-points)) |

## Launch checklist

Before making the repo public and opening production (M8):

- [ ] Security review of the vault, OAuth, login limiter, allow-list and logging code ([security](security.md)).
- [ ] Full git history scanned for secrets and personal data; fixtures confirmed synthetic.
- [ ] Repository made public only after the two items above.
- [ ] Hosting provider and domain chosen; HTTPS working.
- [ ] Production deployed by tag; backups running; a restore tested.
- [ ] Monitoring, alerts and the kill switch tested on staging.
- [ ] Privacy and risk page live ([design-system](design-system.md#privacy-page), [P08](../prd/P08-privacy-and-trust.md)); contact address set.
- [ ] Student guide ("add custom connector") published.
- [ ] Works end to end from the Claude mobile app; VS Code and Cursor checked.
- [ ] Beta group chosen and onboarded before opening to all.
