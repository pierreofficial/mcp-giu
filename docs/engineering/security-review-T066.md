# Security review before production (T066)

The report of the AI security review of [T066](../tasks/T066-security-review.md), run on 2026-12-21 on `main` at `fc2e1da` and brought up to `882a0ea` (the T109, T072 and T065 changes read as a diff), against the production stack in `rg-unimcp-prod` (switzerlandnorth). There is no staging environment (owner decision, [D15 open points](../tdr/D15-azure-container-apps-hosting.md#open-points)), so production is the only environment and the review ran against it before the student launch.

**Result:** no critical or high finding. Three medium findings: one fixed in this PR, two that need the owner (identities and Postgres roles). The low findings are fixed where the fix is small, and the others are recorded with a proposed fix for the owner to accept or schedule.

**Update (2026-12-21):** the owner approved F2, F3 with F9, F6, F7, F10 and Q4, and accepted F8; Q3 (cutting the worker's outbound internet) was declined. They are done in the follow-up PR and in Azure and GitHub, see [Owner decisions](#owner-decisions-2026-12-21). The "Status" column shows the state after it.

## Scope and method

| Area | What was done |
|---|---|
| Code | Every item of T066 step 2: the vault and key handling, OAuth and the login and disconnect pages (CSRF, limits, `GIU_TRUSTED_PROXIES`), the CMS and portal allow-lists, per-user isolation and the file access rule, file-store paths, logging, the archive importer, the worker and LibreOffice rendering. Read by a security-review agent, then checked by hand. |
| Dependencies | `pip-audit` on the locked requirements (`uv export --locked`): no known vulnerability. |
| Git history | `gitleaks` and `trufflehog` on the full history (607 commits, all branches); fixtures read by hand. |
| Infrastructure | `infra/`, `scripts/azure-bootstrap.sh`, the workflows and the Dockerfile, then read-only `az` inspection of the deployed resources (network, Postgres, storage, Key Vault, identities and role assignments, apps, diagnostic settings) and the GitHub repository settings. No resource was changed. |
| Live checks | Passive only, against the production address: TLS versions and certificate, HTTP redirect, response headers, OAuth metadata, and error responses to invalid input on `/token`, `/register`, `/revoke`, `/mcp` and `/disconnect`. No load, fuzzing or brute force; nothing was sent to the GIU CMS. |

## Findings

Ranked by severity. **Fixed** means fixed in the T066 pull request, with tests. **Owner** means the fix needs an owner decision or an owner-only change (role assignments, cost, repository settings); the proposed fix is given, and the owner accepts the risk or schedules the fix ([T066 open questions](../tasks/T066-security-review.md#open-questions)).

| # | Severity | Finding | Status |
|---|---|---|---|
| F1 | Medium | Two forms of a username (`jane`, `GIUAS\jane`) were treated as two students | Fixed; UPN form too (Q4) |
| F2 | Medium | The worker's identity can read every Key Vault secret, `hmac-key` included | Fixed (applied; apps switch after the merge) |
| F3 | Medium | Every app connects to Postgres as the server admin | Fixed (role created; apps switch after the merge) |
| F4 | Low | No HSTS header; `server: uvicorn` banner | Fixed |
| F5 | Low | LibreOffice could fetch URLs and files a PPTX links to | Fixed; worker keeps outbound internet (Q3 declined) |
| F6 | Low | GitHub repository settings: no branch protection, Dependabot off, admin bypass | Fixed in part (applied); rest owner |
| F7 | Low | No diagnostic logs for Key Vault, Postgres and storage | Fixed for Key Vault (applied); Postgres and storage accepted |
| F8 | Low | Key Vault accepts connections from public networks | Accepted |
| F9 | Low | Postgres TLS without certificate verification (`sslmode=require`) | Fixed (with F3) |
| F10 | Low | Base images pinned by tag, not by digest | Fixed; updates by hand |
| F11 | Info | `/privacy` is linked from the login page but returns 404 | Launch blocker, [T070](../tasks/T070-privacy-and-risk-page.md) |
| F12 | Info | Other observations, each accepted with its reason | Recorded |

### F1 (Medium, fixed): two forms of a username were two students

**Evidence.** The login and disconnect pages passed the typed username to the CMS unchanged. Windows accepts both `jane` and `GIUAS\jane` for the same account, but `KeyedHasher.username_key` (`src/giu_cms_mcp/auth/vault.py:127`) only lowercases, so the two forms had different keys. As a result:

- the username limit counted them apart, doubling the 5 failures before a block (and so the risk to the student's Active Directory lockout, [Lockout protection](security.md#lockout-protection));
- a student who signed in once with each form had two `users` rows, so the 401 fan-out after a password change and "disconnect all" each reached only one of them.

**Fix.** `canonical_username` (`src/giu_cms_mcp/cms/client.py:44`) strips a leading `GIUAS\` (any case) and surrounding spaces, and refuses a name of another domain, an empty name, a `\` or `/` left over, or a control character. Login (`web/login.py:646`) and disconnect (`web/disconnect.py:151`) use it before the limiter, the vault and the CMS; a refused name gets the usual "wrong username or password" answer without a CMS request. Tests: `test_the_domain_prefix_names_the_same_student` and `test_a_username_that_cant_be_a_giu_account_is_refused_without_a_cms_request` in `tests/unit/test_login_page.py` and `tests/unit/test_disconnect_page.py`.

**Open → done.** The UPN form (`jane@giu-uni.de`) maps to `jane` too since the owner's [Q4](../tasks/T066-security-review.md#open-questions) answer; see [Owner decisions](#owner-decisions-2026-12-21).

### F2 (Medium, owner): the worker's identity can read `hmac-key`

**Evidence.** `web`, `worker` and `migrate` share the user-assigned identity `id-unimcp-apps-prod` (`infra/modules/apps.bicep:40-56`), which has *Key Vault Secrets User* on the whole vault (`infra/modules/keyvault.bicep:46-49`; confirmed with `az role assignment list --scope <vault>`). The worker's container app references only `database-url`, but code running in the worker can ask the identity endpoint for a Key Vault token and read `hmac-key`. [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md) intends the worker to hold nothing that helps reach the CMS. `hmac-key` alone doesn't decrypt the vault (that needs the client's token, [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)), so this is defence in depth, not a direct exposure.

**Proposed fix.** A second identity for the worker and `migrate` with *Key Vault Secrets User* scoped to the `database-url` secret only, and the web identity scoped to `database-url` and `hmac-key` (role assignments at secret scope). Role assignments are owner-only ([infra README](../../infra/README.md)).

### F3 (Medium, owner): every app connects to Postgres as the server admin

**Evidence.** `database-url` is built from the admin login `unimcp` (`scripts/azure-bootstrap.sh:359-360`), and `web`, `worker` and `migrate` all use it. A SQL injection or a compromised dependency in any app could drop tables or read every row, and the worker (which handles untrusted files) has the same rights as the migrations. No SQL injection was found: queries use SQLAlchemy Core with bound parameters.

**Proposed fix (T066 step 5, [D15 open points](../tdr/D15-azure-container-apps-hosting.md#open-points)).** Three roles: `unimcp` (admin) for `migrate` only; `unimcp_app` with `SELECT, INSERT, UPDATE, DELETE` on the tables for `web`; and for the worker either the same role or a narrower one on the tables it uses. Two Key Vault secrets (`database-url-migrate`, `database-url`) and default privileges so new tables are granted. The owner decides in [T066 Q2](../tasks/T066-security-review.md#open-questions); the change is a follow-up task, since it touches the bootstrap script, Bicep and a migration.

### F4 (Low, fixed): no HSTS, and a server banner

**Evidence.** No response from production had a `Strict-Transport-Security` header (`curl -sI` on `/`, `/healthz`, `/authorize`, the login page and the metadata). ACA redirects HTTP to HTTPS (301), so the risk is the first plain request on a hostile network. Every response had `server: uvicorn`.

**Fix.** `StrictTransportSecurity` (`src/giu_cms_mcp/web/app.py:353`) adds `Strict-Transport-Security: max-age=31536000` to every response, including errors, when `PUBLIC_URL` is `https`. It has no `includeSubDomains`, because `*.azurecontainerapps.io` and the future domain's other hosts aren't ours to pin ([T068](../tasks/T068-domain-and-https.md) can add it with the domain). `uvicorn.run(..., server_header=False)` drops the banner. Tests: `test_over_https_every_response_has_hsts` and the `main()` test in `tests/unit/test_web.py`.

### F5 (Low, fixed): LibreOffice could fetch what a PPTX links to

**Evidence.** A PPTX can link a picture, a video or an OLE object by URL or file path (`TargetMode="External"` relationships). `convert_pptx_to_pdf` gave the deck to LibreOffice unchanged, and LibreOffice may load linked content while converting, so a deck uploaded by any CMS user could make the worker send a GET to a host it names (an internal address included) or read a local file into the rendered slide. Impact is low: the identity and metadata endpoints need headers a plain fetch doesn't send, the worker holds no CMS credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)), and the rendered image goes only to students who can see the file.

**Fix.** `write_without_external_links` (`src/giu_cms_mcp/render/pptx_slide.py:129`) writes the deck LibreOffice converts without any external relationship (and without any target that has a URL scheme); a deck without one is written as it is. Tests in `tests/unit/test_render_pptx_slide.py`, including one with real LibreOffice in the image job.

**Open (T066 step 5).** Whether the worker should also run without outbound internet access ([security: infrastructure](security.md#infrastructure)): see [T066 Q3](../tasks/T066-security-review.md#open-questions).

### F6 (Low, owner): GitHub repository settings

**Evidence** (`gh api`, read-only): `main` has no branch protection and no ruleset, so a push can skip CI; Dependabot alerts and security updates are off; the Actions setting "require actions to be pinned to a full-length commit SHA" is off and any action is allowed (the workflows do pin every action today); the `production` environment's required reviewer can be bypassed by admins (`can_admins_bypass: true`).

**Proposed fix.** A ruleset on `main`: pull request required, the `CI` checks required, no force push or deletion. Turn on Dependabot alerts and security updates. Turn on SHA pinning and allow only GitHub-owned and verified actions, or a list. Set `can_admins_bypass` to false on `production`. All are repository settings the owner changes.

### F7 (Low, owner): no diagnostic logs for Key Vault, Postgres and storage

**Evidence.** `az monitor diagnostic-settings list` is empty for the vault, the Postgres server and the storage account. Secret reads, Postgres connections and authentication failures leave no trace in Log Analytics. The workspace has a daily cap of 0.15 GB.

**Proposed fix.** Send Key Vault `AuditEvent` (small, and the most useful: who read which secret) to the workspace. Postgres and storage logs cost more; add them if the budget allows. Owner decision because it adds ingestion cost.

### F8 (Low, owner): Key Vault accepts public networks

**Evidence.** `publicNetworkAccess: 'Enabled'` (`infra/modules/keyvault.bicep:40`). Access needs an Entra token with an RBAC role, so this exposes only the endpoint. A private endpoint costs about 7 USD a month and would make the owner's setup from Cloud Shell harder.

**Proposed.** Accept with this reason, or set the firewall to deny with the "trusted Microsoft services" bypass once ACA's Key Vault references are confirmed to work through it.

### F9 (Low, owner): Postgres TLS without certificate verification

**Evidence.** `database-url` uses `sslmode=require` (`scripts/azure-bootstrap.sh:359`): traffic is encrypted, but the server certificate isn't verified. The server is reachable only inside the VNet (`publicNetworkAccess: Disabled`, `infra/modules/postgres.bicep:38`; verified with `az postgres flexible-server show`), and TLS 1.2 is the minimum.

**Proposed.** Accept for now. `sslmode=verify-full` needs the DigiCert/Microsoft root CAs in the image and a secret update; worth doing with F3.

### F10 (Low, owner): base images pinned by tag

**Evidence.** `Dockerfile:2` `FROM python:3.12-slim-trixie` and `Dockerfile:9` `ghcr.io/astral-sh/uv:0.13.15` are pinned by tag. A re-tagged image would enter the next build.

**Proposed.** Pin both by digest (`@sha256:...`) and let Dependabot (F6) update them.

### F11 (Info, launch blocker): `/privacy` returns 404

**Evidence.** The login page footer links to `/privacy`, and production answers 404. The privacy page is [T070](../tasks/T070-privacy-and-risk-page.md) (Blocked). It must be live before any student connects ([launch checklist](operations.md#launch-checklist)).

### F12 (Info): other observations, accepted

- `/register` answers a malformed body with the JSON parser's message (`Invalid JSON: key must be a string at line 1 column 2`). It reveals nothing about the server. Accepted.
- Dynamic client registration lets anyone register a client with any name, so a phishing client is possible. The consent page shows the redirect URI's host next to the client name. Accepted in the threat model ([security: threat model](security.md#threat-model), S10).
- Pending authorizations and the `/register` limit are kept in memory, so they're per replica. `web` runs one replica. Accepted; recorded for scaling.
- The deploy identity is Contributor on the resource group, so it could change an app to read secrets. Mitigated: its federated credentials accept only the `production` environment, which needs the owner's approval and deploys only from `main`. Accepted.
- The owner's work e-mail is in the author field of early commits. It is the owner's own address and was chosen by the owner; commits now use the GitHub no-reply address. Accepted, no rewrite of public history.
- The tests are copied into the image (the image job runs them). They hold only fake data. Accepted.
- The worker can read vault ciphertext from Postgres but can't decrypt it without a client's token ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)). By design.
- Backups (T065) widened two settings: the storage firewall lets trusted Azure services in (`bypass: AzureServices`, `infra/modules/storage.bicep:31`) so Azure Backup can take snapshots, and the Recovery Services vault `rsv-unimcp-prod` accepts public networks (`infra/modules/backup.bicep:41`). Trusted services still need a role or the account key, and the snapshot-tier vault holds no data. Accepted.
- The grades box on the login page is now ticked by default (T109), so a student who doesn't untick it lets every AI app read their grades. It is an owner product decision, not a defect: the box is visible, unticking it deletes the cached grades, and no tool can turn it on. Recorded for the privacy page ([T070](../tasks/T070-privacy-and-risk-page.md)).

## Owner decisions (2026-12-21)

The owner answered [T066 Q2 to Q5](../tasks/T066-security-review.md#open-questions) on 2026-12-21. Approved: F2, F3 with F9, F6, F7 (Key Vault only), F10 and Q4. Accepted as they are: F8. Declined: Q3, because the worker downloads the files it extracts from the CMS and so needs outbound internet. What was done:

| # | Decision | Code (follow-up PR) | Applied in Azure or GitHub before the merge |
|---|---|---|---|
| F2 | One identity per app, each reading only its own secrets | `infra/modules/keyvault.bicep`: `id-unimcp-web-prod`, `id-unimcp-worker-prod`, `id-unimcp-migrate-prod`, and *Key Vault Secrets User* at **secret** scope: web `database-url-app` and `hmac-key`; worker `database-url-app`; migrate `database-url-admin` and `app-db-password`. `infra/modules/apps.bicep` gives each app its identity. `grantSecretAccess` (default: when the apps are deployed) keeps the role assignments out of the deploy identity's runs. | Deployment `t066-keyvault` (`infra/modules/keyvault.bicep` only; its what-if showed only creations, and no change to the vault or the owner's role): the three identities and five role assignments exist. The old `id-unimcp-apps-prod` and its vault-wide role stay until the [cleanup](../engineering/operations.md#switching-to-per-app-identities-and-the-app-role-t066). |
| F3 | `migrate` keeps the admin; `web` and `worker` use a DML-only role | `store/app_role.py`: `ensure_app_role` creates or updates `unimcp_app` with `LOGIN` only, `SELECT, INSERT, UPDATE, DELETE` on the tables, `USAGE, SELECT` on the sequences, the same by default on tables later migrations create, and nothing on `alembic_version`. The password reaches Postgres as a SCRAM verifier, not in plain text. `mcp-giu migrate` (`store/migrate.py`) runs the Alembic upgrade and then `ensure_app_role` when `APP_DB_PASSWORD` is set. The app needs no more: it creates nothing at runtime, and it locks with `pg_advisory_xact_lock` only. Tests: `tests/integration/test_app_role.py` (the role can read and change rows, can't create, drop or truncate a table or read `alembic_version`, and gets rights on a table created later), `tests/unit/test_app_role_settings.py`, `tests/unit/test_entrypoint.py`. | Key Vault secrets `database-url-admin`, `app-db-password` (random) and `database-url-app`, made from `database-url` without printing a value. The role `unimcp_app` was created in production by a one-off run of the `migrate` job with the same code, and checked: it logs in over `verify-full`, sees the 17 tables with DML only, can take the advisory lock, and is refused `CREATE TABLE` and `alembic_version`. The temporary job secrets were removed after it. |
| F9 | `sslmode=verify-full` against the right CA | The Dockerfile writes `/etc/ssl/azure-postgres-roots.pem` with the three roots [Azure Database for PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/flexible-server/security-tls) uses (DigiCert Global Root G2, Microsoft RSA and ECC Root 2017), from Debian's store; CI checks it holds three certificates. Both URLs end with `sslmode=verify-full&sslrootcert=/etc/ssl/azure-postgres-roots.pem`. | Both new URLs verified from the production network (TLS 1.3). |
| F6 | Required CI on `main`, Dependabot alerts, SHA pinning | None: `ci.yml` has no path filter, so docs-only and `site/`-only pull requests run the same checks and aren't blocked. | Dependabot alerts on. Ruleset `main: CI must pass` (id 30156628) on the default branch: the checks "Lint, format and type check", "Tests with Postgres" and "Docker image and tests inside it" must pass; no force push or deletion; no review or pull request required and no bypass, so the owner's squash merges go through once CI is green. Actions must be pinned to a full commit SHA (`sha_pinning_required`); every workflow already is. |
| F7 | Key Vault audit logs only | `keyvault.bicep`: diagnostic setting `audit-to-log-analytics`, category `AuditEvent`, to the existing workspace. | Applied with `t066-keyvault`. Postgres and storage logs: not added (cost), accepted. |
| F8 | Accept | None. | None. The vault takes RBAC tokens only; public network access stays on. |
| F10 | Base images by digest | `python:3.12-slim-trixie@sha256:d3483490…` and `uv:0.13.15@sha256:9e1afff0…`. | None. The repository has no Dependabot version updates or Renovate, so nothing bumps the digests: update them by hand, or the owner adds a `dependabot.yml` (below). |
| Q4 | Map `jane@giu-uni.de` to `jane` | `canonical_username` strips a trailing `@giu-uni.de` (any case), after `GIUAS\`; `jane@x@giu-uni.de` and `GIUAS\jane@giu-uni.de@giu-uni.de` are refused; another `@` domain is passed as typed. Tests in `tests/unit/test_login_page.py` and `tests/unit/test_disconnect_page.py`. | None. Only `giu-uni.de`, the university's domain (the CMS and portal hosts), is mapped. The CMS then gets `GIUAS\jane` as for the other forms, so this assumes `jane@giu-uni.de` is the UPN of the account `GIUAS\jane`; no live login with the UPN form was made. |
| Q3 | Declined | None. | None. The worker keeps outbound internet; it has no CMS credentials and decks lose their external links (F5). |

The apps switch to the new identities, secrets and role only when the owner runs the Infra workflow after the merge, in the order in [operations](../engineering/operations.md#switching-to-per-app-identities-and-the-app-role-t066): merge, Deploy (the new image, still on the old configuration), Infra what-if and apply, check, then the cleanup a week later. Until then production runs as before. After the switch, a rollback can only go to images from this merge onward.

Still for the owner:

- **Cleanup (deletions):** the vault-wide *Key Vault Secrets User* role of `id-unimcp-apps-prod`, the identity itself, and the secret `database-url`. Done on 2026-12-23 at 01:08 UTC, after checking that nothing on `main` (infra, workflows, scripts) and no app or job used them. `database-url` is soft-deleted and recoverable until 2027-03-23 (purge protection). Afterwards `web`, `worker` and `notifier` were running and `/healthz` answered 200.
- **Dependabot security updates** (pull requests for vulnerable dependencies) and a `.github/dependabot.yml` for version updates of `docker` (the digests) and `github-actions` (the SHA pins). Not turned on: not part of the decision. Later: `.github/dependabot.yml` was added for weekly version updates of every ecosystem (`uv`, `npm`, `github-actions`, `docker`, `docker-compose`), minor and patch grouped; security updates remain a repository setting.
- **The rest of F6:** `can_admins_bypass: false` on the `production` environment, and allowing only GitHub-owned and verified actions.
- **First Dependabot alerts (for T103, `site/`):** turning alerts on raised three medium advisories for `css-what` 7.0.0 in `site/package-lock.json` (GHSA-4x64-245j-54h4, GHSA-2xp8-p559-r942, GHSA-9j36-46c5-8qff; fixed in 8.1.0). It comes in through `svgo` → `css-select`, which Astro loads only when a site turns on its SVG optimizer. Ours doesn't, so the build never loads them (traced in [T152](../tasks/T152-small-fixes.md)), and the site is static, so no untrusted selector reaches them. Low. Fix: an `overrides` entry `"css-what": "^8.1.0"` in `site/package.json` (if `css-select` 6 accepts it) or a `svgo` update, checked with the site build. Dependabot raised no alert for the server's Python dependencies (the dependency graph reads 89 PyPI packages from `uv.lock`) or the workflows' actions. Later: fixed with the `overrides` entry; `css-select` 6 works with `css-what` 8.1.0, the site builds and `npm audit` in `site/` reports no vulnerabilities.

## Verified as expected

- **Vault ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)).** AES-256-GCM with the user and connection as associated data; the key comes from the client's token and is never stored; OAuth tokens are stored as SHA-256; a reused refresh token revokes the grant; secrets compare with `hmac.compare_digest`.
- **OAuth and login.** PKCE required, exact redirect matching, CSRF tokens on every form, `__Host-` cookies (`Secure`, `HttpOnly`, `SameSite=Strict`), the username and IP limits, and `GIU_TRUSTED_PROXIES` set to the ACA subnet. Live: every invalid request to `/token`, `/register`, `/revoke` and `/mcp` got a JSON OAuth error, no stack trace.
- **Allow-lists ([D08](../tdr/D08-read-only-request-allow-list.md)).** Checked on every request and every redirect hop, for the CMS and the portal; a 401 is never retried.
- **Isolation and files.** Every per-user query filters by `user_id`; shared files go through the access rule; file-store paths are made by our code (`originals/<sha256>.pdf`) and every part is checked against a safe pattern (`store/volume.py`), never a name from the CMS.
- **Logging.** The formatter redacts secrets, hashes, cookies and `Authorization`; `tests/unit/test_logs.py` passes.
- **Archive importer.** YAML read with `SafeLoader`; ZIP entries checked for paths, links, ratios and size (`extract/zip.py`).
- **History.** gitleaks found only two role-definition GUIDs (`infra/modules/keyvault.bicep:16-17`, public Azure constants). trufflehog found only the fake test credentials. Fixtures are hand-written and synthetic. No secret to rotate.
- **Azure.** Postgres private (VNet only, TLS 1.2+, SCRAM); storage denies by default and allows only the ACA subnet; Key Vault RBAC with purge protection; web ingress HTTPS only (`allowInsecure: false`); the worker has no ingress, no `GIU_*` variable and no `hmac-key` reference ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)); the deploy identity is Contributor on `rg-unimcp-prod` only, its federated credentials name only the `production` environment, which needs a reviewer and allows only `main`.
- **Image and CI.** The image runs as uid 10001; `.dockerignore` is an allow-list and the image holds no secret; workflows pin every action by SHA, default to `contents: read` and check out with `persist-credentials: false`; secret scanning and push protection are on.
- **TLS.** TLS 1.1 refused, 1.2 and 1.3 accepted (1.3 negotiates `TLS_AES_256_GCM_SHA384`); Microsoft-managed certificate valid until 2027-03-30; HTTP redirects to HTTPS.
