# Operations

How the service is deployed, run and watched. Most of this is built in M7 and M8 ([roadmap](roadmap.md)). Decisions: [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md) (region), [D15](../tdr/D15-azure-container-apps-hosting.md) (Azure hosting).

## Environments

| Environment | Where | Accounts | Purpose |
|---|---|---|---|
| `dev` | Developer machine, Docker Desktop, `docker compose` (app + Postgres) | Developer's own CMS account via env vars, stdio dev mode | Building and testing ([dev-setup](dev-setup.md)) |
| `production` | Azure Container Apps, Switzerland North, resource group `rg-unimcp-prod`; on its own domain, `connect.giu.unimcp.online`, since 2026-12-22 ([T064](../tasks/T064-staging-deployment.md), [T068](../tasks/T068-domain-and-https.md)) | The owner's own CMS account first; then the beta group, then all GIU students | The public service |

There is no separate staging environment (owner, 2026-12-21). The Bicep takes the environment name as a parameter, so one can be added later.

## Hosting

- **Region:** Europe (decided, [D11](../tdr/D11-hosting-region-and-provider.md)); Switzerland North since 2026-12-21, with a median TCP connect time of about 80 ms (p90 99 ms) to the CMS, which is hosted in Egypt ([D15 "Region"](../tdr/D15-azure-container-apps-hosting.md#region)).
- **Provider: Azure** (decided 2026-12-20, [D15](../tdr/D15-azure-container-apps-hosting.md)), on the owner's own pay-as-you-go subscription, in Switzerland North:
  - Azure Container Apps for `web`, `worker` and the `migrate` job, and the `notifier` ([Notifier](#notifier), off until `deployNotifier` and its key settings are set);
  - Azure Database for PostgreSQL Flexible Server (PostgreSQL 18);
  - an Azure Files share for `/data/files`;
  - Key Vault for secrets;
  - Log Analytics for logs and alerts;
  - Bicep for the infrastructure, deployed by GitHub Actions with OIDC.
- **Domain:** `unimcp.online` ([T068](../tasks/T068-domain-and-https.md)). Production started on the free `*.azurecontainerapps.io` HTTPS address and has served the server on `connect.giu.unimcp.online` since 2026-12-22.
  - **Registrar:** Spaceship, bought by the owner on 2026-12-22, WHOIS privacy on. The owner renews it yearly; if it lapses, both hosts below stop working.
  - **DNS:** the Azure DNS zone `unimcp.online` in `rg-unimcp-prod`, in Bicep (`dnsZoneName`). Spaceship delegates to its name servers `ns1-08.azure-dns.com`, `ns2-08.azure-dns.net`, `ns3-08.azure-dns.org` and `ns4-08.azure-dns.info` (also the Bicep output `dnsNameServers`).
  - **Layout** (owner, 2026-12-22): the domain is generic, one subdomain per university. GIU's server is `connect.giu.unimcp.online` (connector URL `https://connect.giu.unimcp.online/mcp`), its website `giu.unimcp.online`, and the bare domain redirects to the website ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)).
  - **Server records** (Bicep, from `serverHostLabel = 'connect.giu'`): `CNAME connect.giu` → `unimcp-web`'s default address, and `TXT asuid.connect.giu` → the environment's custom domain verification ID. The website's records are [Website](#website).
  - **Certificate:** ACA's free managed certificate `unimcp-web-connect-giu`, bound with SNI. ACA renews it on its own **as long as the `CNAME` keeps pointing at `unimcp-web`** and the hostname stays on the app; removing either stops renewal and the site fails when it expires. HTTP redirects to HTTPS, and `web` sends HSTS ([security](security.md#infrastructure)).
  - **Rollout:** `serverDomainStage` goes `dns` → `hostname` → `live`, one Infra run each ([infra/README.md "Custom domain"](../../infra/README.md#custom-domain)); production has been at `live` since 2026-12-22. At `live`, `PUBLIC_URL` becomes `https://connect.giu.unimcp.online`, so every connector must be added again with the new address.
- **Scale:** one `web` and one `worker` replica, both always on (the worker's minimum is a Bicep parameter). OCR and rendering run only in the worker, so they never slow down tool calls. `web` must stay at one replica while the CMS limits are in-process ([D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)).
- **Cost:** about 55–80 USD a month for the one environment (approximate list prices, [D15 cost estimate](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)), above the 5–20 USD first targeted in D11. The notifier adds about 7–9 USD once it runs ([Notifier](#notifier)). A monthly subscription budget alert (`unimcp`, 70 USD on 2026-12-23) emails the owner at 50, 80 and 100 % spent and at 100 % forecast; it doesn't cap spending. Students' AI usage is on their own AI accounts.

## Deployment

Production is the only deployed environment: the owner chose on 2026-12-21 to go straight to production without a separate staging environment ([T064](../tasks/T064-staging-deployment.md)). The owner's approval on the GitHub `production` environment is the gate before each deploy.

```mermaid
flowchart LR
    PR[PR merged to main] --> CI[CI: checks, tests, image]
    CI --> PUB[Push ghcr.io/pierreofficial/mcp-giu:SHA]
    PUB --> OK{Owner approves<br/>production environment}
    MIG[migrate job]
    MIG --> WEB[Update web, wait for /healthz]
    WEB --> WRK[Update worker]
    WRK --> NTF[Update notifier,<br/>once it exists]
    OK --> KEY[Check who can unwrap<br/>with notifier-vault-key]
    KEY --> MIG
```

- **Image:** on each push to `main`, after the checks, tests and image tests pass, CI pushes `ghcr.io/pierreofficial/mcp-giu:<commit SHA>` (`.github/workflows/ci.yml`, job `publish`). No `latest` tag.
- **Deploy** (`.github/workflows/deploy.yml`, GitHub environment `production`, Azure login by OIDC): after the owner approves, it runs the `migrate` job with the new tag and waits for it to succeed, updates `web` and waits until its new revision is ready and `https://<web address>/healthz` returns 200, then updates `worker`, then the notifier if it exists ([Notifier](#notifier)). Before the migrations it fails if any identity other than the notifier can unwrap with `notifier-vault-key` ([The notifications key check](#the-notifications-key-check)). If any step fails the run fails and `web` stays on, or is put back on, the previous image. Before the owner sets up Azure (repository variable `AZURE_CLIENT_ID` unset) the workflow skips without failing.
- **Migrations** (Alembic) run before the new version starts, as the `migrate` Container Apps job (`mcp-giu migrate`: the upgrade, then the app role `unimcp_app` with the password from `app-db-password`, then, when `NOTIFIER_DB_PASSWORD` is set (from [`notifierSecretsReady`](#turning-it-on)), the notifier role `unimcp_notifier` with the password from `notifier-db-password` ([T113](../tasks/T113-notifications-data-model.md))). They are not undone on a rollback, so each one must keep working with the previous image. That image's own `mcp-giu migrate` doesn't know a newer migration and fails (`Can't locate revision`), so after a release with a migration roll back with `az containerapp update` ([Commands](#commands)), not by running `deploy.yml` with the older SHA: that run stops at `migrate` and leaves `web` and `worker` as they are.
- **Infrastructure:** `infra/main.bicep` with `infra/production.bicepparam`, applied by the manual workflow `.github/workflows/infra.yml` (what-if, then apply when `apply` is ticked) or by `scripts/azure-bootstrap.sh`. The owner's first-time steps are in [`infra/README.md`](../../infra/README.md).
- **Secrets** (database URLs, HMAC key) come from Azure Key Vault ([D15](../tdr/D15-azure-container-apps-hosting.md#secrets)); never in the repo or the image.

### Switching to per-app identities and the app role (T066)

Once, after the T066 follow-up PR ([security review: owner decisions](security-review-T066.md#owner-decisions-2026-12-21)) is merged. Before the merge the agent already created, in production: the Key Vault secrets `database-url-admin`, `app-db-password` and `database-url-app`; the Postgres role `unimcp_app` (with that password, checked over `verify-full`: it can read and change rows, can't create tables or read `alembic_version`); the identities `id-unimcp-web-prod`, `id-unimcp-worker-prod` and `id-unimcp-migrate-prod` with their secret-scoped roles; and the Key Vault audit log setting. The apps still run as before, so nothing changes until step 3. The order matters: the new configuration needs the new image (the `mcp-giu migrate` command and the CA bundle), so the image goes first.

1. Merge the PR and wait for CI to publish `ghcr.io/pierreofficial/mcp-giu:<merge SHA>`.
2. **Deploy:** approve the `production` run of `deploy.yml` for that SHA. It runs `migrate` (still `alembic upgrade head` as the admin), then updates `web` (checks `/healthz`) and `worker`, all with the old identity and secret. Wait for it to succeed.
3. **Infra:** run `infra.yml` without `apply`, approve, and read the what-if. Expect `unimcp-web`, `unimcp-worker` and `unimcp-migrate` to change identity and secrets (`database-url` now points at `database-url-app`, or `database-url-admin` for `migrate`), and `unimcp-migrate` to get the command `mcp-giu migrate` and `APP_DB_PASSWORD`. It must not delete anything. Then run it again with `apply` and approve. `web` and `worker` get new revisions; the old `web` revision serves until the new one is ready, so there is no downtime.
4. **Check:** `https://<web address>/healthz` answers 200; `az containerapp logs show -n unimcp-worker -g rg-unimcp-prod --tail 50` shows no database error; `az containerapp job start -n unimcp-migrate -g rg-unimcp-prod` succeeds (its log ends with `app_role_ready`); `az containerapp show -n unimcp-web -g rg-unimcp-prod --query identity` names `id-unimcp-web-prod` only.
5. **Clean up** (deletions): the vault-wide *Key Vault Secrets User* assignment of `id-unimcp-apps-prod`, then the identity `id-unimcp-apps-prod`, then the secret `database-url` (`az keyvault secret delete`; purge protection keeps it recoverable for 90 days). **Done on 2026-12-23 at 01:08 UTC**, after checking that nothing on `main` (infra, workflows, scripts) and no app or job used them. Afterwards `web`, `worker` and `notifier` were running and `/healthz` answered 200. `database-url` stays recoverable until 2027-03-23 (`az keyvault secret recover`).

Rollback:

- **Before step 3** nothing has switched; roll back the image as usual.
- **After step 3**, `deploy.yml` can roll back only to images from this merge onward: an older image has no `mcp-giu migrate` and no CA bundle, so the run fails at `migrate` and leaves `web` and `worker` as they are. Don't set an older image on `web` or `worker` by hand either; it can't open the database.
- **To undo the switch** (only until step 5, so no longer possible since 2026-12-23): revert the PR's `infra/` changes on `main`, run Infra with `apply`, then roll back the image. The old identity, its vault-wide role and `database-url` are still there.

Rotating the app role's password: put the new password in `app-db-password` and the matching URL in `database-url-app` (same password), run `az containerapp job start -n unimcp-migrate -g rg-unimcp-prod`, then restart `web` and `worker` (`az containerapp revision restart -n <app> -g rg-unimcp-prod --revision <active revision>`). New connections fail with the old password between the job and the restart, so do it in a quiet hour. The notifier role's password rotates the same way, with `notifier-db-password` and `database-url-notifier`, then a restart of `notifier`.

### Azure resources

All in resource group `rg-unimcp-prod`, Switzerland North. `<sfx>` is a short suffix Bicep derives from the resource group and the location. Azure names use the generic `unimcp` prefix; the public name stays GIU MCP ([D15 "Naming"](../tdr/D15-azure-container-apps-hosting.md#naming)).

| Resource | Name |
|---|---|
| Container Apps environment (Consumption) | `cae-unimcp-prod`, with storage `files` mounted at `/data/files` |
| Apps and job | `unimcp-web` (external ingress, port 8000), `unimcp-worker` (no ingress), job `unimcp-migrate` |
| Postgres Flexible Server (B1ms, PostgreSQL 18, private access) | `psql-unimcp-prod-<sfx>-r3`, database `unimcp` |
| Storage account and share | `stunimcpprod<sfx>`, share `files` |
| Key Vault | `kv-unimcp-prod-<sfx>` (secrets `database-url-app`, `database-url-admin`, `app-db-password`, `hmac-key`, `postgres-admin-password`; the old `database-url` was deleted in the [T066 switch](#switching-to-per-app-identities-and-the-app-role-t066) cleanup on 2026-12-23 and is recoverable until 2027-03-23). Access is logged to Log Analytics (`AuditEvent`) |
| Identities | `id-unimcp-web-prod`, `id-unimcp-worker-prod` and `id-unimcp-migrate-prod` (each reads only its own secrets, [Secrets](../tdr/D15-azure-container-apps-hosting.md#secrets)); `id-unimcp-deploy-prod` (GitHub Actions, federated with `environment:production` under both the name-based and the immutable-ID subject; *Contributor* on the resource group, plus the custom role below). The shared identity `id-unimcp-apps-prod` was deleted on 2026-12-23 ([T066 switch](#switching-to-per-app-identities-and-the-app-role-t066), step 5) |
| Custom role (owner-created, outside Bicep) | `unimcp SWA operation status reader`: only `Microsoft.Web/locations/*/read`, assignable at the subscription. The owner created it with the CLI and assigned it at subscription scope to `id-unimcp-deploy-prod` (principal `54c95483-bc20-43a3-8bb4-c09b59ab757d`), so the Infra workflow can poll the status of Static Web App operations, which Azure keeps under the subscription's `Microsoft.Web/locations`, outside the resource group. Neither Bicep nor the bootstrap script creates it: recreate it by hand for a new subscription or deploy identity (below) |
| Network | `vnet-unimcp-prod`: ACA subnet `10.40.0.0/27` (also `GIU_TRUSTED_PROXIES`), Postgres subnet `10.40.0.32/28` |
| Notifier (M14, [T124](../tasks/T124-notifier-infrastructure.md), [Notifier](#notifier)) | Identity `id-unimcp-notifier-prod`, Key Vault key `notifier-vault-key` (RSA 2048, not exportable) and secrets `telegram-bot-token` (stored by hand), `notifier-hmac-key`, `notifier-db-password` and `database-url-notifier` (role `unimcp_notifier`) ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)). App `unimcp-notifier` (no ingress, 1 replica) only once `deployNotifier` is on |
| Logs and alerts | `log-unimcp-prod-<sfx>` (30 days), action group `ag-unimcp-prod` (email receiver `owner`; Azure mobile app push `owner-app` when `alertPush` is on), log alert `alert-unimcp-prod-alert-line`, the four notifier log alerts ([Notifier alerts](#notifier-alerts)), file share size alert |
| [Owner dashboard](#owner-dashboard) | Shared Azure Monitor Workbook "GIU MCP - Overview" (its resource name is a GUID) |
| Website ([Website](#website)) | Static Web App `swa-unimcp-prod` (Free, East US 2: West Europe refused new Static Web Apps on 2026-12-21; the site is static and holds no personal data); identity `id-unimcp-site-deploy` (Switzerland North; GitHub Actions, federated with `environment:website` under both the name-based and the immutable-ID subject, Contributor on the Static Web App only) |

Recreating the custom role (owner, only for a new subscription or deploy identity; `<sub>` is the subscription ID, `<principal>` the deploy identity's object ID):

```bash
az role definition create --role-definition '{
  "Name": "unimcp SWA operation status reader",
  "Description": "Read Static Web App operation status for the deploy identity.",
  "Actions": ["Microsoft.Web/locations/*/read"],
  "AssignableScopes": ["/subscriptions/<sub>"]
}'
az role assignment create --assignee-object-id <principal> --assignee-principal-type ServicePrincipal \
  --role "unimcp SWA operation status reader" --scope /subscriptions/<sub>
```

### Commands

```sh
RG=rg-unimcp-prod
# Address and current image
az containerapp show -n unimcp-web -g $RG --query "{url: properties.configuration.ingress.fqdn, image: properties.template.containers[0].image}"
# Roll back web and worker to an earlier image (deploy.yml by hand with that SHA works
# too, but only if no migration was added since)
az containerapp update -n unimcp-web -g $RG --image ghcr.io/pierreofficial/mcp-giu:<older sha>
az containerapp update -n unimcp-worker -g $RG --image ghcr.io/pierreofficial/mcp-giu:<older sha>
# Revisions and logs
az containerapp revision list -n unimcp-web -g $RG -o table
az containerapp logs show -n unimcp-web -g $RG --tail 100
# Kill switch (see below)
az containerapp exec -n unimcp-web -g $RG --command "mcp-giu kill-switch on"
# Notifications switch (see Notifier)
az containerapp exec -n unimcp-web -g $RG --command "mcp-giu kill-switch --notifications on"
```

### Caches and state across deploys

- **Lost on every new revision or restart of `web`:** the CMS and portal session pools and the per-user rate limiter live in memory (the global caps are in Postgres since [T116](../tasks/T116-shared-rate-budget.md)). After a deploy each student's first call does a fresh NTLM login to the CMS (about 2.3 s). This is expected, not a bug. Open chats keep working: MCP is stateless, so no MCP session is lost ([T137](../tasks/T137-stateless-mcp.md)). `web` runs in single revision mode at one replica, so there is one pool and one set of per-user limits.
- **Kept:** the per-user cache (`cache_entries`), jobs, the vault and settings are in Postgres. The worker runs all the time (min 1 replica), so queued jobs start at once and its hourly retention sweep removes expired rows ([T058](../tasks/T058-vault-expiry-cleanup.md)). A job that was running when the old worker stopped is queued again by the new worker once its lease (`JOB_LEASE_SECONDS`, 3 minutes) has run out, and runs again from the start ([T110](../tasks/T110-worker-crash-reclaim.md)).
- **Kept for good:** the shared file cache (originals and page images) on the Azure Files share. It only grows; see [file cache size](#file-cache-size).

### File cache size

The share quota is the Bicep parameter `fileShareQuotaGiB` (100 GiB). A metric alert emails the owner when the share uses more than `fileShareAlertGiB` (50 GiB). Check the size with:

```sh
az storage share-rm show -g rg-unimcp-prod --storage-account <storage account> -n files --expand stats --query shareUsageBytes
```

### Measured results

Still to do, on production before the beta launch ([T073](../tasks/T073-beta-launch.md); planned as [T064](../tasks/T064-staging-deployment.md) step 11, which closed as won't do): cold start, CMS round trip and NTLM login from the ACA environment, one large PDF extraction and render, peak worker memory, the Postgres version actually created, and the alert channels.

#### Shared rate budget (T116)

Measured locally on 2026-12-22 (Windows, 16 CPUs, Postgres 18 in Docker Desktop on the same machine, `SELECT 1` round trip about 1.3 ms), before (main at 7014b58, the in-process caps) and after [T116](../tasks/T116-shared-rate-budget.md). Production round trips to Azure Postgres are not measured yet; each slot costs two of them.

**Added latency per live request** ([`tests/benchmark/rate_budget.py`](../../tests/benchmark/rate_budget.py), cap 5 a second with the sleep left out, so only the cost of taking a slot is timed):

| Version | One thread: p50, p95, p99 | 8 threads: p50, p95, p99 |
|---|---|---|
| Before: in-process cap | 1, 1, 2 µs | 1, 2, 3 µs |
| First try: four statements, one round trip each | 8.7, 11, 13 ms | 15.5, 125, 250 ms |
| Shipped: one transaction, two round trips (pipeline mode), its own pool | 4.1, 5.3, 6.5 ms | 23, 43, 55 ms |

With 8 threads the slot row's lock makes them queue, so the shipped version is slower at p50 but has a far shorter tail.

Setting `synchronous_commit = off` on the budget's connections gave no gain, so it is not used. In the load test below, where the worker uses up to 8 cores, the cost was 8.5 to 9.5 ms at p50 and 30 to 170 ms at p99. The cost is paid only when a request goes to the CMS or portal; cached reads don't take a slot.

**Load test** ([`tests/benchmark/load.py`](../../tests/benchmark/load.py), 20 students, seed 102). "Burst" is `--spread 10`. "Background" is `--background`: a notifier process takes background CMS slots as fast as it is allowed for the whole run. Slots per second were counted by a trigger on `rate_budget`, by the Postgres clock. Times are in seconds.

| Run | Run time | Other calls p50, p95, max | Waited for the cap | Refused | Live slots, most in one second | Background slots | Total, most in one second | `web` CPU % avg, peak |
|---|---|---|---|---|---|---|---|---|
| Before | 229.5 | 0.73, 2.34, 2.38 | 0 of 110 | 0 | n/a | n/a | n/a | 2.8, 20.9 |
| After | 230.2 | 0.80, 2.41, 2.77 | 0 of 110 | 0 | 5 | none | 5 | 4.4, 30.9 |
| After, in-process cap (`--budget in-process`) | 229.7 | 0.78, 2.38, 2.44 | 0 of 110 | 0 | 4 | none | 4 | 3.4, 17.6 |
| After, background | 229.1 | 0.87, 2.41, 2.73 | 0 of 110 | 0 | 5 | 449 (2.0 a second), most 2 in one second | 5 | 4.2, 22.7 |
| Before, burst | 112.5 | 2.34, 3.32, 5.12 | 65 of 110, 54.0 s in all, max 1.62 | 1 | n/a | n/a | n/a | 7.5, 47.8 |
| After, burst | 134.1 | 2.35, 3.36, 3.55 | 68, 53.7 s, max 1.81 | 0 | 5 | none | 5 | 10.2, 57.9 |
| After, burst, background | 121.1 | 2.36, 3.36, 3.50 | 74, 54.6 s, max 1.78 | 0 | 5 | 206 (1.7 a second), most 2 in one second | 5 | 9.5, 52.2 |

- The cap holds exactly: no second had more than 5 slots in all or more than 2 background slots, and no 6 slots in a row fell within 1 s.
- Live requests kept priority: with a busy notifier, the waits and refusals of live requests stayed as without it, and the notifier was never refused because Postgres was down. In the burst it got fewer slots because live traffic took more.
- Run time and "first-time file until readable" depend on the worker and OCR, not the cap, and vary from run to run (the burst runs took 112 to 134 s). Cached reads took 0.08 s at p50 before and 0.12 to 0.14 s after, the same with the in-process cap on the new code, so that difference is noise on the machine, not the budget.
- The notifier process used 0.5 % of a core on average (peak 2.9 %).
- CMS logins bypass the cap, as before T116: the default run made 150 CMS requests and 110 of them took a slot.

## Website

The public website (M13, [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) is a static site, separate from the MCP server. [T103](../tasks/T103-website-scaffold-and-deploy.md) set up the project and its pipeline; the pages are placeholders until the content tasks (T104 onwards).

| What | Where |
|---|---|
| Source | `site/` (Astro + Starlight, [`site/README.md`](../../site/README.md)), with the tools data `site/src/data/tools.json` exported by `scripts/export_tools.py` ([T105](../tasks/T105-generated-tools-reference.md)) |
| Hosting | Azure Static Web Apps, Free plan: `swa-unimcp-prod` in `rg-unimcp-prod`, East US 2. The region only holds the app's metadata; the files are served from the global edge. West Europe, the first choice, refused new Static Web Apps on 2026-12-21, and Static Web Apps has no Switzerland North region; the site holds no personal data. No SLA: the MCP server keeps working when the site is down |
| Infrastructure | `infra/modules/site.bicep`, part of `infra/main.bicep` and applied with `infra.yml` like the rest |
| Build and deploy | `.github/workflows/site.yml`, when `site/` or the workflow changes. Every run: `npm ci`, `astro check`, build, link check, Lighthouse CI (mobile, every page) and the third-party request check. Pull requests from branches in this repository, except Dependabot's: a preview environment (see below). `main`: deploy to production automatically, with no approval step ([T103](../tasks/T103-website-scaffold-and-deploy.md) Q2). A new push to a PR, or closing it, cancels that PR's older run; a PR's runs never cancel a run on `main` ([T146](../tasks/T146-website-deploys-and-previews.md)) |
| Deploy identity | OIDC login in the GitHub environment `website` (no required reviewer) as `id-unimcp-site-deploy`, client ID in the repository variable `SITE_AZURE_CLIENT_ID`. The job reads the deployment token with `az staticwebapp secrets list`, masks it and passes it to `Azure/static-web-apps-deploy`; it is never stored. While the variable is unset the deploy jobs skip |
| Preview environments | Each PR from a branch in this repository gets its own preview address, shown as the `website` deployment on the PR; it is removed when the PR closes. The Free plan holds 3 at a time; with more open PRs the next preview deploy fails until one closes. PRs from forks and PRs opened by Dependabot only build, so that dependency updates don't use up the previews; to see one, run its branch locally ([T146](../tasks/T146-website-deploys-and-previews.md)) |
| Headers | `site/public/staticwebapp.config.json`: CSP (`'self'` only, plus `data:` images for Starlight's and Pagefind's CSS icons, with hashes of Starlight's inline scripts and style attributes added after each build by `site/scripts/csp-hashes.mjs`), HSTS, `nosniff`, `Referrer-Policy: no-referrer`, framing denied; unknown paths get the custom 404 page with status 404 |
| Addresses | `https://giu.unimcp.online` (`CNAME giu` → the app's default address, custom domain validated by `cname-delegation`), and the bare `unimcp.online` (an Azure DNS alias `A` record to the app, custom domain validated by `dns-txt-token` with `TXT @` and `TXT _dnsauth`; `TXT @` also holds Google Search Console's domain verification, `apexTxtValues`, [T131](../tasks/T131-connector-name-and-logo.md)) redirecting to it ([T108](../tasks/T108-website-custom-domain.md), owner 2026-12-22). The redirect is the app's default-domain setting (`isDefault` in Bicep, [T152](../tasks/T152-small-fixes.md)), since Static Web Apps config can't redirect by host name; it also redirects the free address `https://lemon-glacier-0495f190f.4.azurestaticapps.net`. The records and the `giu` custom domain are in Bicep (`siteHostLabel`, `siteDomainStage`, [infra/README.md "Website domain"](../../infra/README.md#website-domain)); the bare domain's custom domain is added by hand once, because ARM can't wait for a token it hasn't returned. The MCP server is on `connect.giu.unimcp.online` ([T068](../tasks/T068-domain-and-https.md), [Hosting](#hosting)) |
| Server link | The server's `SITE_URL` setting points to the website; its login, consent and disconnect pages link there and `/privacy` and `/` redirect there ([T107](../tasks/T107-server-links-to-website.md)). Production sets it with `siteUrl` in `infra/production.bicepparam`: `https://giu.unimcp.online` (T108). The image deploy doesn't change settings: run `infra.yml` with `apply` after changing it |
| Certificates | Issued and renewed by Static Web Apps, free, while the `CNAME giu`, the alias record and the bare domain's `TXT` records stay in place. The Free plan allows 2 custom domains, which `giu` and the bare domain use up |

Roll back by reverting the change on `main`, or by opening an earlier successful run of the Site workflow on `main` and choosing "Re-run all jobs", which rebuilds and redeploys that commit. A website outage never affects students' connections.

## Monitoring

| Signal | How |
|---|---|
| Health | [`GET /healthz`](#health-endpoint) on the web process: process up, Postgres reachable. The worker's `usage_snapshot` line every 10 minutes shows that it runs and reaches Postgres ([Owner dashboard](#owner-dashboard)); no alert rule watches it. Proposed: a separate CMS reachability check that doesn't log in |
| Errors | Structured logs plus the hosting platform's log alerts (decided, [T062](../tasks/T062-metrics-and-alerts.md) Q1); no separate error-tracking service. Every tool call logs its outcome (`tool_call`), a crash logs its exception type and stack frames only, and everything follows the [logging rules](security.md#logging-rules) |
| Metrics | Counted from log events by the platform's log queries ([metrics from logs](#metrics-from-logs)): calls, outcomes and latency per tool; CMS requests, status and latency; 401s; blocked requests; login attempts and blocks. Not yet logged: CMS requests per user, cache hit rate, job queue length and age |
| Alerts | Each process writes an `alert` log line when a rule fires: CMS errors spike, 401s spike, [parser breakage](#parser-breakage), blocked request attempted (always a bug), kill switch turned on. The platform forwards it by email, Telegram, SMS or phone, and WhatsApp ([alerts](#alerts)). Not yet: job queue stuck |
| Logs | JSON lines on stderr, without passwords, hashes, tokens or message contents ([security](security.md#logging-rules)). Events to watch: `alert`, `cms_request_blocked`, `portal_request_blocked`, `cms_layout_changed`, `cms_auth_rejected`, `portal_auth_rejected`, `cms_request_failed`, `portal_request_failed`, `job_failed`, `job_abandoned`, `kill_switch_on`, `portal_switch_on` |

### Metrics from logs

There is no metrics service: these log events are the metrics ([T062](../tasks/T062-metrics-and-alerts.md)). Count them, or average their durations, with the platform's log queries. None holds a user, a username or CMS content.

| Metric | Event | Fields |
|---|---|---|
| Tool calls, errors and latency per tool | `tool_call` (info) | `tool` (`unknown` for a name that isn't a tool), `duration_ms`, `outcome`: `ok`, the [error code](design-system.md#errors) (`auth_invalid`, `layout_changed`, `rate_limited`, ...), `error` (unknown tool or invalid arguments), `cancelled` (the client disconnected before the reply, [T137](../tasks/T137-stateless-mcp.md); not a bug) or `crash` with `error_type`. `duration_ms` includes up to about 15 s of waiting for the student's own [rate limit](#rate-limits) ([T143](../tasks/T143-wait-instead-of-refusing.md)), so a slow call isn't always a slow CMS: compare with the durations of `cms_request` and `portal_request` |
| Refused `/mcp` requests ([T138](../tasks/T138-log-refused-mcp-requests.md)) | `mcp_request_refused` (info) | `method` (`other` for a non-standard one), `status` (400 or more), `duration_ms`. Nothing about the caller, so it can't be traced to a student. Normal: 401 for a request without a token (how an app discovers the sign-in) or with an expired one, and 405 for GET or DELETE ([T137](../tasks/T137-stateless-mcp.md)). Look into 421 or 403 (wrong `Host` or `Origin`), 5xx, and many 400, 404 or 406 (an app that speaks the protocol differently). A client that leaves before the reply is not counted |
| CMS requests: count, status and latency | `cms_request` (info) | `method`, `path` (no query string), `status`, `duration_ms`. Each NTLM handshake leg is a request, and its 401 is normal |
| CMS requests that got no answer | `cms_request_failed` (warning) | `method`, `path`, `error_type` (for example `ConnectTimeout`), `duration_ms` |
| CMS 401s (credentials rejected) | `cms_auth_rejected` (warning) | `path`. The final 401 of a request, once per session: the client never retries it |
| Blocked requests | `cms_request_blocked` (error) | `method`, `path`, `blocked_total` (blocked in this process since it started) |
| Blocked portal requests | `portal_request_blocked` (error) | `method`, `path`, `blocked_total` (portal requests blocked in this process since it started) |
| Student portal requests: count, status and latency | `portal_request` (info) | `method`, `path` (no query string), `status`, `duration_ms`, as for the CMS ([T088](../tasks/T088-portal-client.md)) |
| Student portal requests that got no answer | `portal_request_failed` (warning) | `method`, `path`, `error_type`, `duration_ms` |
| Requests refused by the global cap | `global_rate_limited` (warning) | `upstream` (`cms` or `portal`), `refused_total` (refused live requests: by the shared budget since migration `0020`, or by `web`'s in-process fallback since it started). Many of them mean the server is busy enough to [tune the cap](#rate-limits) |
| The shared rate budget can't be reached | `rate_budget_unavailable` (warning) | `upstream`, `error` (only the exception type). `web` uses its in-process cap for the next 10 s; the notifier sends nothing ([rate limits](#rate-limits)) |
| Student portal 401s and closed services | `portal_auth_rejected` (warning), `portal_user_refused` (warning; no portal request for that student until they reconnect), `portal_service_closed` (info) | `path` only: never the closed reason or a query string |
| Logins not sent after a 401 ([T122](../tasks/T122-password-stopped-alert.md)) | `student_login_refused` (warning, field `upstream`: a 401 was recorded under the per-student login lock), `cms_login_blocked`, `portal_login_blocked` (info: that system already refused the password, so no credentials were sent) | `path` only |
| Parser breakage | `cms_layout_changed` (error) | `page` (the page type) |
| Course pages parsed ([T156](../tasks/T156-course-page-parsing.md)) | `course_page_parsed` (info) | `duration_ms`, `chars` (the page's length), `tags` (how many start tags). The web process answers nobody else during `duration_ms`. A page with a changed layout is counted too |
| Login attempts and blocks | `login_succeeded`, `login_wrong_credentials`, `login_limit_reached` | See [T053](../tasks/T053-login-page.md) and [security](security.md#login-page-protection) |
| Turning notifications back on at sign-in ([T123](../tasks/T123-password-expiry-estimate.md)) | `login_rearm_shown` (the "notifications will turn back on" page), `login_rearm_declined` (the student unticked it), `telegram_notifications_rearmed` (field `rearmed`: false if the state changed meanwhile); `login_rearm_unknown` (a lapsed or unknown page), `login_rearm_csrf_failed` (warning); `login_rearm_check_failed`, `login_rearm_failed` (error: the sign-in still completes, notifications stay stopped) | `error` (only the exception type) |
| Password expiry note in tool replies ([T123](../tasks/T123-password-expiry-estimate.md)) | `password_note_added` (info), `password_note_failed` (warning: the reply goes back without the note) | `error_type` for a failure |
| Failed jobs | `job_failed` (worker) | `job_id`, `kind`, `error` (the job's own message, or only the exception type) |
| Jobs left `running` by a worker that died ([T110](../tasks/T110-worker-crash-reclaim.md)) | `job_reclaimed` (warning: queued again), `job_abandoned` (warning: failed after `JOB_MAX_ATTEMPTS` claims, with its file for `extract` and `ocr`) | `job_id`, `kind`. A few after a deploy or restart are expected; `job_abandoned` means a file crashes the worker every time |
| A running job's lease | `job_lease_lost` (warning: the job was reclaimed while its handler still ran; its result is dropped), `job_lease_renewal_failed` (warning: retried at the next renewal) | `job_id`, `kind`; `error` (only the exception type) for a failed renewal. `job_lease_lost` means a worker was stalled longer than `JOB_LEASE_SECONDS` |
| Failed reclaim runs | `job_reclaim_failed` (warning: tried again a minute later) | `error` (only the exception type) |
| Older files read again in the background ([Files read again](#files-read-again-after-an-extraction-change)) | `reextraction_failed` (warning: the file keeps its old text) | `error` (only the exception type) |
| PDF pages whose drawing and formula hints failed ([T144](../tasks/T144-complete-file-reading.md)) | `pdf_hints_failed` (warning, once per file: the text is kept, those pages may lack a `view_page` hint) | `pages` (how many), `error` (only the exception types) |
| PDF pages whose tables weren't looked for ([T150](../tasks/T150-pdf-tables.md)) | `pdf_tables_failed` (warning, once per file: those pages keep their text without Markdown tables) | `pages` (how many), `error` (only the exception types; `TimeoutError` means the file used up its 10 seconds) |
| PDF pages that weren't checked for hidden text ([T165](../tasks/T165-hidden-text.md)) | `pdf_hidden_text_failed` (warning, once per file: those pages keep their text without marks) | `pages` (how many), `error` (only the exception types; `TimeoutError` means the file used up its 5 seconds) |
| Embedded pictures that couldn't be read ([T164](../tasks/T164-unread-pictures.md)) | `pictures_not_read` (warning: the page keeps the rest of its text) | `pictures` (how many), `error` (only the exception types, `unknown format`, or `not decoded` for a mask or a picture over 50 megapixels) |
| Images of important pages ([Images drawn in the background](#images-drawn-in-the-background), [T145](../tasks/T145-lecture-images-with-text.md)) | `lecture_images_done` (info, once per file); `lecture_images_not_chosen` (warning: that file's or slide deck's pages are listed instead), `lecture_image_failed` (warning: one page), `lecture_images_failed` (warning: tried again, at most 3 times), `lecture_images_given_up` (warning); `lecture_image_unreadable` (web, warning: the stored image is missing, the page is listed) | `file_id`, `seconds`, `images` for a finished file; `error` in the worker (without content), `page_no` and `error_type` for the web one. Never a file name |
| Pages drawn for `view_page` ([T149](../tasks/T149-fast-page-images.md)) | `pages_drawn` (info, once per file and batch); `page_lane_failed` (warning: the database or the memory was short, it goes on a second later), `deck_conversion_failed` (warning: drawing its pages tries the conversion once more, and a second failure fails their jobs); `Slide conversion interrupted` (warning: LibreOffice took over 2 minutes or was killed, for example for lack of memory; its slides can be asked for again after 10 minutes, and the third time counts as the deck's own failure); `between_ocr_failed` (warning: a new file's extraction or first images failed between two OCR pages; OCR goes on) | `file_id`, `pages`, `seconds` (without the time in the queue); `error` |
| Which AI app is calling ([T149](../tasks/T149-fast-page-images.md)) | `client_name_unread` (warning: the database didn't answer, so the call is treated as an unknown app and gets the images) | `error_type` |
| Waking the worker ([T149](../tasks/T149-fast-page-images.md)) | `job_listener_failed` (warning: tried again every 10 s; the worker still looks for jobs every second) | `error` (only the exception type) |
| Totals of students and connections ([Owner dashboard](#owner-dashboard)) | `usage_snapshot` (worker, info: every 10 minutes and when it starts), `usage_snapshot_failed` (warning: tried again 10 minutes later) | `students_connected`, `students_active_24h`, `students_active_7d`, `students_sign_in_needed`, `connections_active`, `telegram_linked`, `notifications_on`, `notifications_stopped`: totals only. `error` (only the exception type) for a failure. Every worker logs its own line, so take the latest or the highest, never a sum |

#### Notifier metrics (T126)

The notifier's events ([What it runs](#what-it-runs)) are its metrics. Each query reads the console lines of `unimcp-notifier`; none returns a student, a chat or a message.

| Metric | Event and fields |
|---|---|
| Checks per category and result, and their duration | `notify_check`: `category`, `result`, `duration_ms` |
| Messages sent, per category | `notify_sent`: `category` |
| Auth stops per hour | `notify_auth_stopped`: `upstream` |
| The background share of each budget | `notify_budget` (every minute): `upstream`, `slots`, `waited`, `busy`, `background_rps`, `window_seconds`. `slots / (background_rps × window_seconds)` is the share of the notifier's own cap it used |
| Telegram send failures, 429s and drops | `notify_send_failed` (`error`), `notify_send_throttled` (`retry_after`), `notify_send_dropped` (`category`, `reason`) |
| Unwraps per hour | Key Vault's `AuditEvent` rows for `KeyUnwrap` on `notifier-vault-key` (`AzureDiagnostics`), next to `notify_round` (each round unwraps at most once) |

```kusto
// Checks per category and result, last 24 hours
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(24h) and ContainerAppName_s == "unimcp-notifier"
| where Log_s has '"event": "notify_check"'
| extend entry = parse_json(Log_s)
| where entry.event == "notify_check"
| summarize checks = count(), p95_ms = percentile(toint(entry.duration_ms), 95)
    by category = tostring(entry.category), result = tostring(entry.result)

// The background share of each budget, per hour
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(24h) and ContainerAppName_s == "unimcp-notifier"
| where Log_s has '"event": "notify_budget"'
| extend entry = parse_json(Log_s)
| summarize used = sum(toint(entry.slots)), busy = sum(toint(entry.busy)),
    allowed = sum(todouble(entry.background_rps) * todouble(entry.window_seconds))
    by upstream = tostring(entry.upstream), bin(TimeGenerated, 1h)
| extend share = round(100.0 * used / allowed, 1)

// Unwraps on notifier-vault-key per hour, and by whom
AzureDiagnostics
| where TimeGenerated > ago(24h)
| where ResourceProvider == "MICROSOFT.KEYVAULT" and OperationName in ("KeyUnwrap", "KeyDecrypt")
| where id_s contains "/keys/notifier-vault-key"
| summarize unwraps = count() by caller = identity_claim_oid_g, status = httpStatusCode_d, bin(TimeGenerated, 1h)
```

### Files read again after an extraction change

When a release raises `EXTRACTION_VERSION` ([D14](../tdr/D14-compact-complete-file-reading.md) decision 4, [T144](../tasks/T144-complete-file-reading.md)), the worker reads the older PDF, PowerPoint, Word, notebook, `.text`, ZIP and image files again from their kept originals:

- It starts by itself 2 minutes after the worker starts, so that the previous version's worker is gone, and only runs when no job is due, one file at a time and at most about one a second. A student's new file waits at most for the file being read.
- Stored files stay readable with their old text until their new text is saved. There are no CMS requests.
- OCR is repeated for pages whose own text changed or whose pictures weren't all found before, and for files that had failed. If the file was read before `OCR_VERSION`, the version OCR itself last changed in, the scanned pages and pictures OCR had read are read again too ([T160](../tasks/T160-renew-ocr-text.md)). Those jobs have priority 5, behind every other job.
- Until OCR finishes, a page keeps the text it had, and it keeps it for good if OCR fails, finds nothing or runs out of time (5 minutes for a file). `read_file` names only pages that are missing text as still being read.
- Raise `OCR_VERSION` to the new `EXTRACTION_VERSION` only when a release changes what OCR reads. Otherwise a new version doesn't repeat OCR.
- A file with a changed page is also checked for important images again. The images already drawn are kept.
- Expect the worker's CPU to be busy until the older files are done. For version 2 ([T150](../tasks/T150-pdf-tables.md) and T160), OCR of about 25 scanned pages and 511 pictures should take 10 to 20 minutes. This is an estimate from 6 minutes for 27 pages and 310 pictures on a PC limited to 1 CPU. How many files are left:

```sql
SELECT ext, status, count(*) FROM files
WHERE extraction_version < 2 AND ext IN ('docx', 'ipynb', 'jpeg', 'jpg', 'pdf', 'png', 'pptx', 'text', 'zip')
GROUP BY 1, 2 ORDER BY 1, 2;

-- Files whose OCR isn't finished. Everything is done when both queries return nothing.
SELECT count(DISTINCT file_id) FROM jobs
WHERE kind = 'ocr' AND status IN ('queued', 'running') AND priority = 5
HAVING count(*) > 0;
```

After a rollback the previous image ignores the version and keeps serving the new text. Files it stores get its own, older version and are read again after the next deploy. To get the old text back too, revert the change and raise `EXTRACTION_VERSION` once more.

### Owner dashboard

One page in the Azure Portal with the state of the service, for the owner ([T142](../tasks/T142-owner-dashboard.md)). It is an Azure Monitor Workbook, which is free, reads the same logs as above and Azure's own metrics, and shows totals only: no name, ID, hash or row per student.

**Open it:** in the [Azure Portal](https://portal.azure.com), open the resource group `rg-unimcp-prod`, choose the Azure Workbook "GIU MCP - Overview" (filter the list by type if needed) and then **Open Workbook**. It is also under **Workbooks** in the menu of the workspace `log-unimcp-prod-<sfx>`. Bookmark the page to come back faster. It needs a login that can read the resource group. The page doesn't update by itself: use its **Refresh** button, or set **Auto refresh** there.

| Part | Shows | Period |
|---|---|---|
| Is everything working? | OK, Problem or No data for the web server, worker, bot and database | Now |
| Students now | The totals in the next table | The worker's last count, at most an hour old |
| Last 24 hours | Tool calls, not completed, crashes, sign-ins, notifications sent, alerts | 24 hours |
| Students over time | Connected, active and notifications on | The time range picker (7 days at first; the logs go back 30) |
| Tools | Calls over time, how they ended, most used tools with usual (p50) and slow (p95) time, crashes. A `cancelled` call counts as a call, not as "Not completed". The times include waiting for the student's own [rate limit](#rate-limits) | Picker |
| Sign-ins | Succeeded, wrong password, rate limited, CMS not available | Picker |
| Telegram notifications | Sent and not delivered over time and by kind, and checks | Picker |
| Servers and database | Copies running, restarts, CPU, memory; database CPU, storage, connections | Picker |
| Alerts and errors | The latest [alerts](#alerts), one row per rule and hour, and warnings and errors by event | Picker |
| Log data per day | MB a day, next to the 150 MB daily limit | 14 days |

What each number means:

| Number | Counts | Good to know |
|---|---|---|
| Students connected | Different students with at least one connection that is `active` and was used in the last 90 days | A student who removes the app without disconnecting still counts until the 90 days pass |
| Active, last 24 hours / 7 days | Connected students whose latest use (`connections.last_used_at`) is in that time | A use is a sign-in, or a question that needed the CMS or the portal. An answer that comes only from saved data isn't seen, and the time is written at most once an hour, so the real number can be a little higher. A student who disconnected since isn't counted |
| AI app connections | Connections that are `active` and were used in the last 90 days | One student can have several |
| Telegram linked | Students with a linked Telegram chat | Also with notifications off |
| Notifications on | Students the bot checks for now | |
| Must sign in again | Students with no usable connection because the university refused their saved password | Usually a changed password. They leave this number when they sign in again or the old connection is deleted |
| Notifications stopped | Students whose notifications stopped because their password was refused | |

How the status is decided:

- **Web server:** a problem when Azure's check of `/healthz` failed 3 times or more in the last 10 minutes. One or two are normal while a new version starts.
- **Worker:** OK when it logged `usage_snapshot` or `usage_snapshot_failed` in the last 30 minutes. A very long OCR job can delay the line.
- **Bot:** OK when it logged `notify_budget` in the last 10 minutes.
- **Database:** a problem when the last count failed, or `/healthz` found the database down after the last count. OK when it answered a count in the last 30 minutes.

`notify_poll_conflict` alerts are normal for a few minutes after every update of the notifier.

**Change it:** edit [`infra/modules/dashboard.bicep`](../../infra/modules/dashboard.bicep) and the queries in `infra/modules/dashboard/`, then run Infra with `apply`. Changes saved in the portal are overwritten by the next run. A query may read only fields that identify nobody; `tests/integration/test_dashboard_queries.py` checks this.

### Alerts

Decided in [T062](../tasks/T062-metrics-and-alerts.md): structured logs plus the platform's built-in alerting, sent by email, Telegram, SMS or phone, and WhatsApp. Every process (`web`, `worker`, dev mode, the CLI) watches its own log events (`giu_cms_mcp.alerts`). When a rule fires it writes one critical `alert` line; the platform needs a single log alert on that line.

```json
{"ts": "2026-12-20T10:15:02.120+00:00", "level": "critical", "process": "web", "logger": "giu_cms_mcp.alerts", "event": "alert", "rule": "cms_layout_changed", "count": 1, "page": "home"}
```

| `rule` | Fires when | Extra fields | First action |
|---|---|---|---|
| `cms_request_blocked` | A request was blocked by the allow-list (the blocked count is above zero). Always a bug ([security](security.md#request-allow-list)) | `method`, `path`, `blocked_total` | Find the code that built the request from the `cms_request_blocked` lines; fix it |
| `portal_request_blocked` | A student portal request was blocked by the portal allow-list or deny list ([T089](../tasks/T089-portal-allow-list.md)). Always a bug ([security](security.md#request-allow-list)) | `method`, `path`, `blocked_total` | Find the code that built the request from the `portal_request_blocked` lines; fix it |
| `cms_layout_changed` | A parser didn't find the elements it expects. One alert per page type | `page` | [Parser breakage](#parser-breakage) |
| `kill_switch_on` | The process saw the [kill switch](#kill-switch) turn on (it reads the setting when a CMS request is about to leave), or started with `CMS_PAUSED` set | `source` (`database` or `environment`) | Confirm it was intended |
| `portal_switch_on` | The process saw the [portal kill switch](#portal-kill-switch) turn on, or started with `PORTAL_PAUSED` set | `source` (`database` or `environment`) | Confirm it was intended |
| `cms_auth_rejected_spike` | 10 or more CMS 401s (`cms_auth_rejected`) within 5 minutes | `threshold`, `window_seconds` | [Incident basics](#incident-basics): 401 spike |
| `cms_errors_spike` | 10 or more CMS server errors (status 500 or more) or failed requests (`cms_request_failed`) within 5 minutes | `threshold`, `window_seconds` | Check whether the CMS is down; consider the kill switch if it is struggling |
| `notify_webhook_set` | The notifier found a webhook set on the bot, which only someone holding the token can do ([F4](security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)) | none | [Leaked bot token](#leaked-bot-token) |
| `notify_poll_conflict` | Telegram's `getUpdates` answered 409 Conflict: another process polls with the same token, or a webhook is set (F4) | none | Check that only one notifier replica runs; if it does, [leaked bot token](#leaked-bot-token). Expected for a few minutes after a deploy or Infra run that makes a new notifier revision: the old and new revisions poll at once until the old one stops (8 alerts on 2026-12-22, each right after a deploy). Act if it continues 15 minutes after the last revision change |
| `notify_unwrap_failed` | A notifications copy didn't open. One alert per `reason` | `reason` (`unavailable`, `refused`, `corrupt`) | `unavailable`: Key Vault's status, nothing lost. `refused` or `corrupt`: see [The notifications key](#the-notifications-key); several at once, [suspected notifier compromise](#suspected-notifier-compromise) |
| `notify_auth_stopped_spike` | 5 or more `notify_auth_stopped` (a student's password was rejected and their notifications stopped) within 1 hour | `threshold`, `window_seconds` | Check whether the CMS or portal changed its login ([incident basics](#incident-basics)); if not, many students changing passwords at once may mean they were told to |
| `notify_send_throttled_spike` | 5 or more Telegram 429s (`notify_send_throttled`) within 10 minutes | `threshold`, `window_seconds` | The send queue backs off by itself; if it keeps firing, lower `GLOBAL_PER_SECOND` in `src/giu_cms_mcp/notify/telegram.py` |

- **Cooldown:** a rule (for `cms_layout_changed`, each page type) alerts at most once every 15 minutes. `count` is how many times it matched since its last alert; for a spike, the events in the window.
- **Per process:** each process counts its own events, and the counts restart with the process. With several `web` replicas the spike thresholds apply to each replica.
- **Content:** an alert copies only the fields above, never a user, a username or CMS content, and goes through the same formatter as every log line.
- Notifier rules (done in [T126](../tasks/T126-notifications-monitoring-and-alerts.md)): the five `notify_*` rows above, plus four platform log alerts that the app can't raise itself ([Notifier alerts](#notifier-alerts)). Student notifications use their own bot, separate from the ops alert channel.
- The thresholds, window and cooldown are defaults (`AUTH_REJECTED_SPIKE`, `CMS_ERRORS_SPIKE`, `AUTH_STOPPED_SPIKE`, `SEND_THROTTLED_SPIKE`, `DEFAULT_COOLDOWN_SECONDS` in `src/giu_cms_mcp/alerts.py`); change them there.

#### Wiring the channels at deploy time

Bicep creates the log alert and an action group with the email receiver ([D15](../tdr/D15-azure-container-apps-hosting.md#logs-and-monitoring), [T064](../tasks/T064-staging-deployment.md)) and, with `alertPush` (on in production since [T069](../tasks/T069-production-deployment.md)), an Azure mobile app push receiver; Telegram, SMS, phone and WhatsApp are not done yet. The app side is done; the platform needs:

1. **Logs collected.** The platform keeps the containers' stderr in a searchable log store (on Azure Container Apps, a Log Analytics workspace).
2. **One log alert rule:** "any log line whose `event` is `alert`", checked every 5 minutes, firing on one result or more, with the lines' `rule`, `count`, `process` and extra fields in the notification. For example, in Azure Monitor (Log Analytics):

   ```kusto
   ContainerAppConsoleLogs_CL
   | where Log_s has '"event": "alert"'
   | extend entry = parse_json(Log_s)
   | where entry.event == "alert"
   | project TimeGenerated, ContainerAppName_s, rule = tostring(entry.rule), count_ = toint(entry["count"]), entry
   ```

3. **The channels**, all on that one rule (in Azure, one action group):
   - **Email:** the platform's email notification (action group email receiver). Done.
   - **Azure mobile app push:** free. `alertPush` in `infra/production.bicepparam` adds a push receiver for the Azure account `ALERT_EMAIL` (the owner's Azure sign-in). The owner installs the Azure app on the phone, signs in with that account and allows notifications. Active after the next Infra run.
   - **SMS and phone:** the platform's SMS and voice notifications, if they support the maintainers' country; otherwise a webhook to an SMS and voice provider (for example Twilio). Both cost money per message or call, so they wait for the owner.
   - **Telegram:** a webhook to a small relay (for example a Logic App or function) that calls the Telegram Bot API `sendMessage` with the alert's fields. Create the bot with BotFather; the bot token and chat ID are secrets. Planned in [T128](../tasks/T128-ops-alerts-to-telegram.md).
   - **WhatsApp:** the same relay, calling the WhatsApp Business Cloud API (or Twilio's WhatsApp API). Business-initiated messages need an approved message template.
   - Keep every token (bot, WhatsApp, SMS provider) in Key Vault, never in the repo or the image.
4. **Test on production before the beta launch** ([launch checklist](#launch-checklist)): turn the [kill switch](#flipping-it) on and call any tool that reads the CMS. The process logs a `kill_switch_on` alert when it sees the switch; confirm every channel receives it, then turn the switch off.

On another provider the shape is the same: a log alert on `event == "alert"`, its own email and SMS notifications, and a webhook relay for Telegram and WhatsApp.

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
- The tool returns the `layout_changed` error ([design-system](design-system.md#errors)) instead of empty results, and a `cms_layout_changed` [alert](#alerts) fires with the page type (not the HTML, not the user).
- Fix: describe the change, write a new synthetic fixture, update the parser ([add-cms-parser skill](../../.github/skills/add-cms-parser/SKILL.md)), ship through a PR.
- `page: group_chat` may come from the first chat with posts rather than a change: the post markup was never seen live and is assumed ([cms-reference](cms-reference.md#group-chat-chatstngroupchataspx)). An empty chat still reads as empty.
- Cached good data for other pages keeps working.

## Rate limits

- **Per-user** rate limit and a **global** cap on requests per second toward the CMS. Per user: 30 requests per minute with a burst of 10 (decided 2026-12-19), enforced in the session pool since [T010](../tasks/T010-per-user-rate-limiter.md) ([cms-reference](cms-reference.md#politeness)); what happens to a request over it is in the next item. Global: at most 5 requests per second for the whole server (decided 2026-12-20), enforced in the session pool since [T059](../tasks/T059-global-cms-cap.md) and set by `GIU_CMS_GLOBAL_RPS` ([dev-setup](dev-setup.md#environment-variables)). The global cap is checked after the per-user limit, so a request refused per user takes no global slot. A request over the cap waits for a slot; one that can't get a slot in time returns `rate_limited` at once, without being sent, and logs `global_rate_limited`. How long it may wait is under **Over the global CMS cap** below. Since [T116](../tasks/T116-shared-rate-budget.md) the cap is kept in Postgres, so it stays global across processes and replicas.
- **Over the per-user limit, a tool call waits** ([T143](../tasks/T143-wait-instead-of-refusing.md)): its requests wait for the student's allowance in the order they arrived, CMS and portal in one queue, for about 15 seconds in all per tool call (`CALL_MAX_WAIT_SECONDS`). A call that would need longer returns `rate_limited` without waiting for nothing.
  - The limit itself is unchanged: waiting never sends more than 30 requests in a minute.
  - The wait blocks neither the event loop nor another student, and holds no database connection. A student's portal requests run one at a time in a worker thread (at most 64 threads for everyone); time spent behind a slow portal doesn't count against the 15 seconds.
  - A client that disconnects ends its call's wait within about a quarter of a second, and the request it waited for stays in the allowance.
  - `sync` and `get_portal_service_status` never wait: they are refused at once and return what they have. `sync` also counts waiting requests as used, so it leaves the allowance to the student. Loading after a reply doesn't wait either.
  - **Files loaded after a reply** have an allowance of their own, 40 a minute per student, and take only global slots that nobody needs ([T163](../tasks/T163-load-course-on-open.md), [course loading](#course-loading)).
  - The notifier and the sign-in don't use the per-user limiter, so nothing changes for them.
- **Over the global CMS cap, a tool call waits** ([T158](../tasks/T158-wait-for-the-cms-cap.md)): its requests get the next free slots in the order they arrived, until 40 seconds after the call started (`CALL_MAX_CAP_WAIT_SECONDS`). That is one limit for the whole call, so a call that reads many pages doesn't wait 40 seconds for each. The rate stays 5 a second.
  - `sync`, `get_portal_service_status`, portal requests and everything outside a tool call wait up to 2 seconds per request. So does a call past its 40 seconds, so its last requests still get a free slot.
  - The wait holds no thread and no database connection. A first download waits while it holds the lock for its own file, so only students who want that same file wait with it.
  - A call that is cancelled while it waits leaves its slot unused: a fifth of a second for the others.
  - One student can't fill the queue: the per-user limit comes first, so at most 30 of the 300 slots in a minute are theirs.
- **Student portal:** portal requests share each student's CMS allowance, one request per hop, the session bootstrap included ([T088](../tasks/T088-portal-client.md)). They also pass a global cap of their own, 5 requests per second by default (`GIU_PORTAL_GLOBAL_RPS`), counted the same way, with a wait of up to 2 seconds ([T059](../tasks/T059-global-cms-cap.md)). It is separate from the CMS cap because the portal is another server; both leave from the same IP.
- **Shared budget, live first** ([T116](../tasks/T116-shared-rate-budget.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 5): each upstream has one `rate_budget` row ([data model](data-model.md#rate_budget)), shared by `web` and the notifier. Every slot is one short transaction: lock the row (`SELECT ... FOR UPDATE`), read the Postgres clock, decide, write back.
  - **Live** requests (tool calls) book the next slot of the 5 a second and wait for it, as long as described above.
  - **Background** requests (the notifier) take a slot only when one is free now, live requests took fewer than half the cap's slots in the last second (2 or fewer of 5, counting slots booked ahead), and their own cap allows it: `NOTIFY_CMS_RPS` and `NOTIFY_PORTAL_RPS`, default 2.5, which allows 2 in any one second. Otherwise they try again when it could change, and give up with `RateBudgetBusy` after 30 s. So live requests always have at least 3 of the 5 slots of any second, and a busy notifier stops taking slots while live traffic is 3 a second or more.
  - **If Postgres can't be reached** (connect timeout 2 s, row lock 1 s, statement 2 s), the process logs `rate_budget_unavailable` and for the next 10 s `web` uses its old in-process cap (5 a second, the same waits) and the notifier sends nothing (`RateBudgetUnavailable`). Live tool calls keep working. While `web` is on its fallback, a notifier that can still reach Postgres could add its 2 a second on top, for at most those 10 s at a time.
  - **Cost:** one transaction of two round trips (psycopg pipeline mode) on a pool of its own, about 4 ms a request on a local Postgres; see [measured results](#shared-rate-budget-t116).
- One reused CMS session per student (a fresh login costs about 2.3 s).
- The shared file cache means each lecture file is downloaded and processed once.

## Kill switch

One setting pauses **all** CMS traffic, for example if the university asks.

- Stored as the `cms_paused` row of the `settings` table ([data-model](data-model.md#settings)), with an environment variable override (`CMS_PAUSED`) so it works even if the database is unhealthy.
- While on: no CMS request leaves the server, including logins. The CMS client checks the switch before every request, each NTLM handshake leg and each redirect hop included ([T060](../tasks/T060-kill-switch.md)). Tools return `cms_paused` ("The service is paused for now and isn't contacting the CMS. Try again later."); cached data may still be served (proposed). The login page shows "This service is paused" ([T053](../tasks/T053-login-page.md)).
- Turning it on is logged, and each process that sees it on sends a `kill_switch_on` [alert](#alerts) to the maintainers.
- Test it on production before the beta launch, with only the owner's account.

### Flipping it

Run the command where `DATABASE_URL` is set, for example in the app image (on Azure, the same command in the `web` app with `az containerapp exec`):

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

## Portal kill switch

The student portal (M11) has its own switch, decided in [T088](../tasks/T088-portal-client.md) Q3. It pauses **portal** traffic only, for example if the university asks about the portal but not the CMS. The [kill switch](#kill-switch) above keeps stopping both: the portal client checks both switches before every request, redirect hop and NTLM leg.

- Stored as the `portal_paused` row of the `settings` table ([data-model](data-model.md#settings)); a missing row counts as off. Override: `PORTAL_PAUSED=1`, which works like `CMS_PAUSED` (forces it on for the process's lifetime).
- While on: no portal request leaves the server. Portal tools return `cms_paused` ("The service is paused for now and isn't contacting the student portal. Try again later."); CMS tools keep working.
- Flip it with the same command and `--portal`: `mcp-giu kill-switch --portal on | off | status`, or in SQL: `INSERT INTO settings (key, value) VALUES ('portal_paused', 'true') ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now();`.
- Read like the CMS switch: at most once a second, keeping the last value if the database can't be read.

| Event | When |
|---|---|
| `portal_switch_set` | The command turned the portal switch on (warning) or off (info). Field `paused` |
| `portal_switch_on` | A process saw the portal switch turn on, or started with `PORTAL_PAUSED` set (warning, and an [alert](#alerts)). Field `source` |
| `portal_switch_off` | A process saw the portal switch turn off (info) |
| `portal_request_paused` | A portal request was refused while the portal switch was on (info). Fields `method` and `path`, no query string |

## Lecture images switch

`read_file` attaches the images of important pages ([T145](../tasks/T145-lecture-images-with-text.md)). One setting turns that off, for example if an app handles a reply with images badly. It needs no new build or restart, and applies from the next call.

```sh
mcp-giu kill-switch --images on      # stop attaching images
mcp-giu kill-switch --images off     # attach them again
mcp-giu kill-switch --images status

# on Azure, in `web`
az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch --images on"
```

- `on` means the images are **paused**, as with the other switches. It is the row `lecture_images_paused` of the `settings` table; a missing row counts as off. In SQL: `INSERT INTO settings (key, value) VALUES ('lecture_images_paused', 'true') ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now();`. There is no environment variable.
- While on, `read_file` returns text only, with a `view_page` note on each page with images, as before T145. Parts then end at the text limit only, and no call waits for an image ([T147](../tasks/T147-images-per-part.md)). Every reply then also has its text as structured content, the shape it had before T145. The worker stops choosing and drawing pages after the step in progress, and continues where it stopped once the switch is off again. Images already drawn stay, and `view_page` uses them.
- **Apps with an old tool list:** an app that still holds the `read_file` definition from before T145 rejects a reply with images, because that definition promised structured content. While the switch is on, such an app can read every reply. For the first deploy, turn the switch on before the new image starts, and off once open chats had time to load the new definition.
- What each app gets while images are on is a list in the code, `ai_apps.py` ([design-system](design-system.md#what-each-app-gets), [T149](../tasks/T149-fast-page-images.md)). If ChatGPT or Gemini starts to show attached images, remove its line there. With the switch on, `view_page` still works in every app but Gemini's.
- The command logs `lecture_images_switch_set` with the field `paused`.

### Images drawn in the background

The worker does this only when no job is due, newest file first, and a file only after its text and OCR are finished. The exception is a file a student has just opened: its first 8 images come before its OCR ([T149](../tasks/T149-fast-page-images.md)). How far it is:

```sql
SELECT f.ext, coalesce(p.visual, 'not checked') AS visual, count(*) AS pages,
       count(p.image_path) AS drawn, count(*) FILTER (WHERE p.visual_queued) AS waiting
FROM file_pages p JOIN files f ON f.id = p.file_id
WHERE f.status = 'ready' GROUP BY 1, 2 ORDER BY 1, 2;
```

- After the first deploy the worker's CPU is busy until all stored files are done, after the [re-reading](#files-read-again-after-an-extraction-change) of a file if that is due. Expect about 0.3 MB on the share per important page ([measured](reading-benchmark.md)); the share alert covers it.
- After a change to the rule that chooses pages, look at every page again with `UPDATE file_pages SET visual = NULL, visual_queued = false; UPDATE files SET visual_attempts = 0;`. Files stay readable, and drawn images are kept.
- After a rollback the previous image ignores the new columns and serves text with notes.

## Course loading

When a student opens a course, `web` loads the rest of its files after the reply ([T163](../tasks/T163-load-course-on-open.md), [P05](../prd/P05-search-and-sync.md) R10). `get_course`, `outline`, `search` with a `course`, `read_file` and `view_page` open a course; `list_courses` doesn't. What to load is worked out before every file as "links on the page minus stored files", so a restart or a deploy needs no care.

### Switch it off

Loading stops within one file, with no new build or restart:

```sh
mcp-giu kill-switch --loading on      # stop loading courses
mcp-giu kill-switch --loading off     # load them again
mcp-giu kill-switch --loading status

# on Azure, in `web`
az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch --loading on"
```

- `on` means loading is **paused**, as with the other switches. It is the row `course_loading_paused` of the `settings` table; a missing row counts as off. In SQL: `INSERT INTO settings (key, value) VALUES ('course_loading_paused', 'true') ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now();`. There is no environment variable.
- While on, `read_file` and an explicit `sync` work as usual, and `search` and `outline` give the `sync` call for the files not read yet. A `sync` then works only inside its own call.
- The CMS kill switch stops loading too.
- **Rollback** is by image only. There is no migration: the previous image ignores the setting, and reads the queued jobs in the same order.
- The command logs `course_loading_switch_set` with the field `paused`.

### Limits

| Limit | Value | Where |
|---|---|---|
| Time after the student's last call in which a download may start | 30 s | `loading.LOADING_SECONDS` |
| Courses at a time per student | 1, the last opened first; 5 are remembered for an hour | `loading.MAX_NOTED_COURSES` |
| Downloads | 40 in a row, then 40 a minute per student | `session_pool.LOADING_FILES_PER_MINUTE` |
| Student's page requests kept free | 4 of the burst of 10 | `loading.RESERVED_REQUESTS` |
| Reading an opened course's page again | when its copy is older than 2 minutes | `loading.PAGE_REREAD_SECONDS` |
| Background requests at once, all students | 4 | `background.MAX_BACKGROUND_REQUESTS` |
| Logins | with the session already open only, at most 3 per loading | `background.MAX_LOGINS` |
| Tries of a failing download, or of a temporary extraction or OCR error | 3, at least 5 minutes apart | `store.download.MAX_ATTEMPTS`, `RETRY_SECONDS` |
| Tries after a permanent error (404, too large, password, corrupt, unsupported) | none; a download error is kept in memory, so a restart allows one more | `store.download` |
| Files put off until the small ones are done | over 10 MB | `store.download.LARGE_FILE_BYTES` |
| Wait of a `search` for the files closest to the question | 8 s | `tools.search.WAIT_SECONDS` |
| Students loading at once above which a `search` doesn't wait | 10 | `loading.CROWD` |

**Worst case toward the CMS.** One student can cause 40 downloads and 30 other requests in a minute, on one connection. The whole server never sends more than the 5 requests a second of `GIU_CMS_GLOBAL_RPS`, which didn't change. Loading takes a slot only when it is free and leaves one more free, so all students' loading together stays near 4 a second. Two results: 30 files need at least 6 to 8 seconds, and 50 students who open 50 different new courses of 30 files wait about 6 minutes for the last file, while their own calls keep going first.

On the worker, files that load by themselves come after everything a student waits for ([data-model](data-model.md)), and get the normal priority when a student asks for one. They get no first page images until then.

### In the logs

| Event | Meaning |
|---|---|
| `course_loading` | One loading ended (info). `files` downloaded, `failed`, `duration_ms` and `reason`: `done`, `time` (30 s without a call), `paused`, `held` (the student's call took over), `session` (the CMS session ended), `rate_limited`, `cms_paused`, `cms_unavailable`, `stopped` (shutdown) or `error`. All but `done` and `paused` go on with the student's next call |
| `course_loading_failed` | An unexpected error ended a loading (warning), with `error_type` |
| `course_loading_no_session` | After a reply from the cache, the student's credentials couldn't be read for loading (warning). The CMS login itself comes after the reply |
| `course_page_without_items` | A course page that had items came back with none. Nothing was taken as removed |

## Study skills switch

`outline` with a `task` puts the rules of one study skill before the file list, and four prompts use the same text ([T148](../tasks/T148-study-skills.md)). One setting turns that off, for example to compare answers with and without skills. It needs no new build or restart, and applies from the next call.

```sh
mcp-giu kill-switch --skills on      # stop sending the skills
mcp-giu kill-switch --skills off     # send them again
mcp-giu kill-switch --skills status

# on Azure, in `web`
az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch --skills on"
```

- `on` means the skills are **paused**, as with the other switches. It is the row `study_skills_paused` of the `settings` table; a missing row counts as off. In SQL: `INSERT INTO settings (key, value) VALUES ('study_skills_paused', 'true') ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now();`. There is no environment variable.
- While on, `outline` ignores `task`, and `explain_file`, `summarize_course`, `exam_prep` and `quiz_me` have their steps from before T148.
- The `task` argument, its one-paragraph description and one sentence in the server instructions (about 160 tokens) stay, because apps load them once per chat. They ask for nothing the reply lacks.
- To compare, use a new chat each time: a skill sent earlier in a chat is still in its context.
- The switch is for every student, not for one account.
- The command logs `study_skills_switch_set` with the field `paused`.

## Notifier

Opt-in Telegram notifications (M14, [P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)). The infrastructure is [T124](../tasks/T124-notifier-infrastructure.md); the service itself is [T117](../tasks/T117-notifier-service-and-scheduler.md).

- **App:** `unimcp-notifier`, the same image with the command `mcp-giu notifier`, 0.25 vCPU and 0.5 GiB, exactly one replica, always on (it long-polls Telegram, so nothing would wake it from zero), **no ingress**.
- **Identity:** `id-unimcp-notifier-prod`. It reads only `database-url-notifier`, `telegram-bot-token` and `notifier-hmac-key` (Key Vault Secrets User on each secret), and has Key Vault Crypto User on the key `notifier-vault-key` only. `web` has **no** role on the key ([F8](security-review-T111.md#f8-low-planned-webs-permission-to-read-the-public-key-isnt-pinned-down)); the owner has Key Vault Reader on it (metadata and public part only, for `scripts/azure-bootstrap.sh notifier-key`), which can't unwrap.
- **Environment:** `DATABASE_URL` (the role `unimcp_notifier`, owner decision O4), `TELEGRAM_BOT_TOKEN`, `NOTIFIER_HMAC_KEY` (secrets), `NOTIFIER_VAULT_KEY_ID` (the key's URI, without a version) and `AZURE_CLIENT_ID` (its identity, for the managed-identity login), and `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION`, the same non-secret values `web` gets ([The notifications key](#the-notifications-key)); `SITE_URL`, linked from the bot's `/help`; and the rate caps `GIU_CMS_GLOBAL_RPS`, `GIU_PORTAL_GLOBAL_RPS` (the same as `web`'s) and `NOTIFY_CMS_RPS`, `NOTIFY_PORTAL_RPS` ([Shared rate budget](#shared-rate-budget-t116)). Nothing else: no `hmac-key`, no app or admin database URL, and `mcp-giu notifier` exits at start-up if it sees any other `GIU_*` variable ([F1](security-review-T111.md#f1-high-accepted-o1-a-compromised-notifier-can-log-in-as-every-opted-in-student)).
- **Database role:** `migrate` creates `unimcp_notifier` with the password in `notifier-db-password` ([T113](../tasks/T113-notifications-data-model.md)); only `migrate` reads that secret.
- **Cost:** about 7–9 USD a month while it runs ([D15](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)); the identity and key cost nothing measurable.

### Turning it on

Two parameters in `infra/production.bicepparam` keep it off until each step is safe, because Container Apps fails a revision whose Key Vault secret is missing and a role assignment on a missing secret fails the deployment:

| Parameter | What it does | Turn it on when |
|---|---|---|
| `notifierSecretsReady` | The notifier's identity gets its three secrets; `migrate` gets `NOTIFIER_DB_PASSWORD` (from `notifier-db-password`) to create `unimcp_notifier` | `telegram-bot-token`, `notifier-hmac-key`, `notifier-db-password` and `database-url-notifier` exist, and the image's `migrate` creates the role ([T113](../tasks/T113-notifications-data-model.md)) |
| `deployNotifier` | Creates `unimcp-notifier` (and implies `notifierSecretsReady`) | The image has `mcp-giu notifier` ([T117](../tasks/T117-notifier-service-and-scheduler.md)) |

The identity, the key and the key's role assignments don't wait: Infra creates the first two, and the owner's `scripts/azure-bootstrap.sh secrets` the roles (the notifier's Crypto User and the owner's Key Vault Reader). The owner's steps are in [`infra/README.md`](../../infra/README.md#notifier).

### What it runs

`mcp-giu notifier` ([T117](../tasks/T117-notifier-service-and-scheduler.md), `src/giu_cms_mcp/notify/service.py`) loads its settings, then under the advisory lock `notifier_startup` checks the deployed key (`check_deployed_key`) and re-wraps copies on an older key version (`rewrap_copies`). It exits with code 1 if a setting is missing or invalid or the key check fails. Then it runs, until `SIGTERM`:

- **Rounds.** Claims due `notify_schedule` rows (`FOR UPDATE SKIP LOCKED`, leased for 15 minutes) of students whose state is `on`, outside their quiet hours. It groups each student's due categories into one round: one unwrap, at most one login per system, the per-student advisory lock, and the switches checked again before each login. Checks due within a quarter of their cadence on a system the round already logs in to ride along. This cuts logins about in half on the CMS and by two thirds on the portal for 4% more checks (measured in [T117](../tasks/T117-notifier-service-and-scheduler.md#how-it-was-built)). Requests go through the notifier's allow-list (D18 decision 3.3, no file paths) and take `background` slots of the [shared rate budget](#shared-rate-budget-t116).
- **Cadences** (P13 R9–R15), each a setting in minutes: `NOTIFY_<CATEGORY>_MINUTES` and, for exam seats and the transcript, `NOTIFY_<CATEGORY>_FAST_MINUTES`:

  | Category | Normal | Faster |
  |---|---|---|
  | `cms_content`, `announcement_changes` | 15 minutes | |
  | `attendance_warnings`, `midterms` | 1 hour | |
  | `exam_seats` | 1 hour | 15 minutes |
  | `transcript` | 24 hours | 2 hours |
  | `course_grades` | 6 hours | |

  A category switches to its faster cadence for everyone after the first new item, and back after `NOTIFY_FAST_QUIET_DAYS` (3) days without one ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.1). Each next check gets ±10% random jitter so students spread out; a rate-limited check comes back within 15 minutes.
- **Telegram.** Long polling for the bot's commands ([T115](../tasks/T115-telegram-link-flow.md)). A send queue of at most 1 message a second per chat and 25 overall, with back-off for up to 1 hour, then the message is dropped and found again by the next check. A 403 unlinks the chat. Nothing is sent while notifications are paused.
- **Every hour** (and at start-up): `getWebhookInfo` (an error if a webhook is set), and the connection-expiry warnings 7 days and 1 day before an unused connection expires (P13 R34).

| Event | When |
|---|---|
| `notifier_started`, `notifier_stopped` | Start-up finished; the process stopped |
| `notify_key_check_failed` | The deployed key didn't match `NOTIFIER_PUBLIC_KEY` or couldn't be read (error); the process exits |
| `notify_round` | A round ended. Fields `categories`, `ran`, `reason` (`busy`, `not_on`, `no_checks`, `quiet`, `no_chat`, `no_copy`, `auth_stopped`, `failed`, or empty), `logins`, `duration_ms` |
| `notify_check` | One category's check. Fields `category`, `result` (`ok`, `baseline`, `closed`, `locked`, `rate_limited`, `error`), `duration_ms` |
| `notify_check_failed`, `notify_round_failed`, `notify_scheduler_failed`, `notify_periodic_failed` | Something failed and was logged with its `error` class only; the loop goes on |
| `notify_auth_stopped` | A 401: the student's copy is deleted and their notifications stopped (warning). Field `upstream` |
| `notify_request_blocked` | The notifier's allow-list refused a request (error). Fields `method`, `path` |
| `notify_request_paused` | A request was refused because notifications are paused |
| `notify_sent` | A message was sent. Field `category` |
| `notify_send_failed`, `notify_send_dropped` | A send failed and will be retried (field `error`); a message was dropped (fields `category`, `reason`: `blocked`, `rejected`, `retries_exhausted`) |
| `notify_record_failed` | The fingerprints or sent-log row after a send couldn't be written (error); the item is sent again at the next check |
| `notify_poll_failed`, `notify_command_failed`, `notify_chat_blocked_failed` | Long polling, a bot command or the unlink after a 403 failed (field `error`) |
| `notify_expiry_warnings_queued` | Connection-expiry warnings were queued. Field `count` |
| `notify_password_alerts_queued` | "Password stopped working" alerts were queued, at most one per stop, after quiet hours ([T122](../tasks/T122-password-stopped-alert.md)). Field `count` |
| `notify_password_warnings_queued` | Password expiry warnings (7, 3 and 1 days before the estimate) were queued, once each per estimate, outside quiet hours ([T123](../tasks/T123-password-expiry-estimate.md)). Field `count` |
| `notify_back_on_queued` | "✅ Notifications are back on." was queued after a sign-in turned them back on, once per re-arm ([T123](../tasks/T123-password-expiry-estimate.md)). Field `count` |
| `notify_webhook_set` | A webhook is set on the bot (error): see [Rotating the bot token](#rotating-the-bot-token) and [F4](security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging) |
| `notify_webhook_check_failed` | `getWebhookInfo` failed (warning) |
| `notify_budget` | Every minute, one per upstream (`cms`, `portal`): the notifier's background use of the [shared rate budget](#shared-rate-budget-t116) in the last minute. Fields `upstream`, `slots` (taken), `waited` (slots that had to wait), `busy` (requests that gave up), `background_rps`, `window_seconds`. Also the notifier's heartbeat: it is logged whatever the switches ([T126](../tasks/T126-notifications-monitoring-and-alerts.md)) |
| `notify_send_throttled` | Telegram answered 429 to a send (warning); the queue waits `retry_after` seconds |
| `notify_poll_conflict` | `getUpdates` answered 409 Conflict (error): another process polls with the same token, or a webhook is set ([F4](security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)) |
| `notify_copies_deleted`, `notify_copies_delete_failed` | `mcp-giu notifications delete-all-copies` deleted every copy (warning, field `count`), or couldn't write the database (error) |
| `notify_rebaselined`, `notify_rebaseline_failed` | `mcp-giu notifications rebaseline` forgot every fingerprint (warning, field `count`), or couldn't write the database (error) |

No event holds a message, a username, a chat ID or a page's content.

### Telegram bot

- The bot is **GIU Alerts**, username `@mcpuni_bot` ([T112](../tasks/T112-telegram-bot-setup.md) Q1). `web` gets the username as `TELEGRAM_BOT_USERNAME` (`mcpuni_bot`, from `telegramBotUsername` in the Bicep), not a secret, for its links.
- The token is only in Key Vault, as `telegram-bot-token`, readable only by the notifier's identity. It is never in the repository, `.env.example`, the workflow or the logs; the code reads it into a `Secret`.
- Group joining is off and privacy mode on, so the bot works only in private chats. **Never set a webhook:** the notifier long-polls, and checks hourly that no webhook is set ([F4](security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging), [T117](../tasks/T117-notifier-service-and-scheduler.md)).

### Rotating the bot token

Do it if the token may have leaked, or as a routine. Messages stop between steps 1 and 3, so do it in a quiet hour.

1. In BotFather: `/revoke`, choose `@mcpuni_bot`. The old token stops working at once; copy the new one.
2. Store it from your own machine, without it reaching the shell history (paste into the file with an editor):

   ```sh
   az keyvault secret set --vault-name kv-unimcp-prod-kdjza -n telegram-bot-token --file token.txt -o none && rm token.txt
   ```

3. Restart the notifier so it reads the new version (Key Vault references follow the latest version, but only a new or restarted revision reads it):

   ```sh
   az containerapp revision restart -n unimcp-notifier -g rg-unimcp-prod \
     --revision "$(az containerapp show -n unimcp-notifier -g rg-unimcp-prod --query properties.latestRevisionName -o tsv)"
   ```

4. Check: the notifier's log shows no Telegram `401`, and `getMe` with the new token returns `mcpuni_bot`; `getWebhookInfo` shows no webhook.

A leaked token needs more than this (who used it, what they sent): see [Leaked bot token](#leaked-bot-token).

### Notifications switch

One setting stops **every** notifier check and message, without affecting tool calls ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 5).

- Stored as the `notifications_paused` row of the `settings` table ([data-model](data-model.md#settings)); a missing row counts as off. Override: `NOTIFICATIONS_PAUSED=1` in the notifier's environment, which works like `CMS_PAUSED` (forces it on for the process's lifetime).
- The [kill switch](#kill-switch) and the [portal kill switch](#portal-kill-switch) stop the notifier's requests too.
- The notifier checks it before every round and before each login, and its send queue holds messages while it is on ([T117](../tasks/T117-notifier-service-and-scheduler.md)).
- Flip it with the same command and `--notifications` (on Azure in `web`, which has the database URL: `az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch --notifications on"`):

  ```sh
  mcp-giu kill-switch --notifications on      # pause all notifications
  mcp-giu kill-switch --notifications status  # on or off, and since when
  mcp-giu kill-switch --notifications off     # resume
  ```

- Without the command, the same in SQL: `INSERT INTO settings (key, value) VALUES ('notifications_paused', 'true') ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now();`.

| Event | When |
|---|---|
| `notifications_switch_set` | The command turned the notifications switch on (warning) or off (info). Field `paused` |

### The notifications key check

`scripts/check_notifier_key_access.py` runs in every Deploy (before the migrations) and at the end of every Infra run ([F8](security-review-T111.md#f8-low-planned-webs-permission-to-read-the-public-key-isnt-pinned-down)). It lists every role assignment that applies to `notifier-vault-key`, inherited ones included, and fails if any principal other than `id-unimcp-notifier-prod` has a role whose data actions include `unwrapKey` or `decrypt` (wildcards counted, `notDataActions` subtracted, a role it can't read counted as allowing it). Before the key exists it passes with a notice. If it fails, remove the named assignment (owner) and run the workflow again.

### The notifications key

How `web` and the notifier use `notifier-vault-key` ([T114](../tasks/T114-notifications-key.md), [security](security.md#notifications-key-d18)).

- **`web`** has no role on the key. It gets three non-secret settings: `NOTIFICATIONS_ENABLED` (`true` lets it write notifications copies; unset or `false`, the default, it writes none), `NOTIFIER_PUBLIC_KEY` (the key version's public part, as a PEM or the base64 of its DER on one line) and `NOTIFIER_KEY_VERSION` (that version, the last part of its key ID). With `NOTIFICATIONS_ENABLED` on and either missing or invalid, `web` exits with code 1 at start-up.
- **The notifier** gets the same two values, `NOTIFIER_VAULT_KEY_ID` and `AZURE_CLIENT_ID`. At start-up it reads that key version from Key Vault and exits unless its public part is `NOTIFIER_PUBLIC_KEY` ([F8](security-review-T111.md#f8-low-planned-webs-permission-to-read-the-public-key-isnt-pinned-down)). It unwraps with `{NOTIFIER_VAULT_KEY_ID}/{version of the copy}`, so copies wrapped under an older version still open while that version is enabled.
- Get the values (read-only):

  ```sh
  az keyvault key show --vault-name kv-unimcp-prod-kdjza -n notifier-vault-key --query key.kid -o tsv   # .../keys/notifier-vault-key/<version>
  az keyvault key download --vault-name kv-unimcp-prod-kdjza -n notifier-vault-key --version <version> -e PEM -f notifier-public.pem
  ```

| Event | When |
|---|---|
| `notify_unwrap_failed` | A copy didn't open. Field `reason`: `unavailable` (warning; Key Vault unreachable, throttled, failing or refusing the identity; the copy is kept for the next round), `refused` (error; Key Vault refused the key version or the request) or `corrupt` (error; the data key doesn't open the copy). On `refused` and `corrupt` the copy is deleted, notifications turned off and the student told once |
| `notify_unwrap_message_failed` | The Telegram message after such a failure wasn't sent (warning). Field `error`, the error's class |
| `notify_rewrap_failed` | A copy couldn't be re-wrapped during a rotation and was left as it was (warning). Field `reason`, as above |
| `notify_rewrap_done` | A re-wrap pass ended (info). Fields `rewrapped`, `failed`, `version` |
| `portal_refused_hook_failed` | A portal 401 couldn't stop the student's notifications or delete their copy (error). Field `error`. The login guard already recorded the 401 in the same transaction as the login ([T122](../tasks/T122-password-stopped-alert.md)), so this is only a second try |

### Rotating the notifications key

Routine (yearly, or to move to RSA 3072 before 2030), or when the key may be exposed. No student has to sign in again ([T111 F9](security-review-T111.md#f9-low-planned-key-rotation-silently-stops-everyones-notifications)).

1. Create a new version (owner): `az keyvault key rotate --vault-name kv-unimcp-prod-kdjza -n notifier-vault-key`, or `az keyvault key create` with the same name, type and size. The old version stays enabled.
2. Download the new version's public PEM (above) and set `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION` to it on **both** `web` and the notifier, then deploy. New copies are wrapped under the new version; the notifier still opens old ones.
3. The notifier re-wraps every copy under the new version at start-up (`rewrap_copies`, [T117](../tasks/T117-notifier-service-and-scheduler.md)); check its `notify_rewrap_done` line.
4. When `SELECT key_version, count(*) FROM notifier_vault GROUP BY 1` shows only the new version, disable the old one: `az keyvault key set-attributes --vault-name kv-unimcp-prod-kdjza -n notifier-vault-key --version <old> --enabled false`. A copy still on it fails as `refused` at its next round: it is deleted and the student asked to link again.

To move to RSA 3072 ([F15](security-review-T111.md#f15-info-confirmed-rsa-2048-in-the-standard-vault)), step 1 must be `az keyvault key create --vault-name kv-unimcp-prod-kdjza -n notifier-vault-key --kty RSA --size 3072 --ops wrapKey unwrapKey`, not `rotate`, which keeps the current size. Creating a key with an existing name adds a version, so the role assignments on the key stay. Then do steps 2 to 4 as usual; `NOTIFIER_PUBLIC_KEY` changes size, and the notifier's start-up check compares it with the new version. Do it before 2030.

### Notifier alerts

Four Azure Monitor log alerts that the notifier can't raise itself, defined in `infra/modules/alerts.bicep` and created only when `notificationsLive` is true (`deployNotifier` and `notifierSecretsReady`; [infra README](../../infra/README.md#notifier)). They use the same action group as the `alert` rule. Their queries are in `infra/modules/notifier-alerts/` and are tested against sample log lines (`tests/integration/test_notifier_alert_queries.py`, on the Kusto emulator) ([T126](../tasks/T126-notifications-monitoring-and-alerts.md)).

| Alert (`alert-unimcp-prod-notifier-…`) | Fires when | Severity, checked | First action |
|---|---|---|---|
| `down` | No `notify_budget` line, which the notifier logs every minute whatever the switches, for 10 minutes | 1, every 5 minutes; resolves itself | `az containerapp logs show -n unimcp-notifier -g rg-unimcp-prod --type system`: start-up exits (key check, settings) or crashes. Expected during a planned stop |
| `budget-at-cap` | For an hour, in every 5 minutes, a background CMS or portal request gave up (`busy`), or the notifier took at least 90% of its background cap | 3, every 15 minutes; resolves itself | Checks are falling behind. Look at `notify_check` durations and the [budget share](#notifier-metrics-t126); lower the check frequencies or ask for a bigger share in `cms/rate_budget.py` ([T116](../tasks/T116-shared-rate-budget.md)) |
| `unwrap-by-other` | Key Vault's audit shows an unwrap with `notifier-vault-key` by any identity other than the notifier's, or one it refused or failed | 0, every 5 minutes; stays until closed | Find the caller (`identity_claim_oid_g`) and the IP. Not the owner testing: [suspected notifier compromise](#suspected-notifier-compromise). If the caller is the notifier and the status 429 or 5xx, Key Vault was throttling or failing (also `notify_unwrap_failed` `unavailable`) |
| `unwraps-above-expected` | In the last hour, more unwraps with the key than the notifier asked for: each `notify_round` at most once and each copy in `notify_rewrap_done` once, plus 20% and 20 | 1, every 15 minutes; stays until closed | Compare the audit's unwraps per hour with `notify_round` ([metrics](#notifier-metrics-t126)). Unwraps without rounds: [suspected notifier compromise](#suspected-notifier-compromise) |

- **Expected false alarms.** The owner unwrapping by hand (fires `unwrap-by-other`); a planned notifier stop or a revision that fails to start (`down`); a busy hour of rewraps logged late (`unwraps-above-expected`, which the slack mostly absorbs). `scripts/check_notifier_key_access.py` reads role assignments only and never unwraps.
- **Unwrap alerts need the audit.** They read the vault's `AuditEvent` (`AzureDiagnostics`, [T066 F7](../tasks/T066-security-review.md)); if its diagnostic setting is removed, they go quiet, not red.
- **Cost:** about $1.50 a month for each rule checked every 5 minutes and $0.50 for each checked every 15 (Azure Monitor pricing, December 2026): about $4 a month, only while `notificationsLive` is true.
- The notifier's own app rules (`notify_webhook_set`, `notify_poll_conflict`, `notify_unwrap_failed` and the spikes) are in the [alert rule table](#alerts) and go out through the same `alert` line.

### Notifier runbooks

Every runbook starts the same way, from your own machine:

```sh
az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch --notifications on"
```

This pauses every check and message ([Notifications switch](#notifications-switch)). Resume with `--notifications off` once the runbook says so. `mcp-giu notifications …` refuses to run while notifications are not paused.

#### Leaked bot token

When `notify_webhook_set` or `notify_poll_conflict` fires (with one notifier replica), when the token turned up somewhere, or when students report messages the notifier didn't send ([F4](security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)). Whoever holds the token can read new messages sent to the bot and message every student who ever started it.

1. Pause notifications (above).
2. [Rotate the bot token](#rotating-the-bot-token): `/revoke` in BotFather first; that ends the other holder's access at once. Then store and restart.
3. With the new token, `getWebhookInfo` must show no webhook; if one is set, `deleteWebhook`. Note the URL first: it is where the other holder received updates.
4. Find out what was sent: the notifier's `notify_sent` lines and the students' reports. Telegram keeps no list of what another holder sent; ask affected students for screenshots.
5. If anything was sent in the bot's name, message the linked students (from the notifier's send path, or a short manual note) that the messages weren't from GIU, and that the bot never asks for a password.
6. Resume notifications and check the next `notify_round` and a `notify_sent`.

#### Rotating the notifier hmac key

`notifier-hmac-key` keys the fingerprints of what each check has seen ([F5](security-review-T111.md#f5-medium-planned-fingerprints-are-equal-across-students)). A new key makes every stored fingerprint unmatchable, so without step 3 the next round would message every student about every item.

1. Pause notifications (above).
2. Store the new key from your own machine: `python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > key.txt && az keyvault secret set --vault-name kv-unimcp-prod-kdjza -n notifier-hmac-key --file key.txt -o none && rm key.txt`.
3. Forget everything seen: `az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu notifications rebaseline --yes"`. It deletes every fingerprint and sent-log entry (`notify_rebaselined`, with the count).
4. Restart the notifier ([Rotating the bot token](#rotating-the-bot-token) step 3) so it reads the new key.
5. Resume notifications. Each check's next run is a silent `baseline` (`notify_check` `result`); messages start with the run after it. Anything that changed between steps 1 and 5 is part of the baseline, so is not announced.

#### Suspected notifier compromise

When `unwrap-by-other` or `unwraps-above-expected` points at someone other than the owner, when the notifier's identity or image may be taken over, or when the Key Vault audit shows reads of `telegram-bot-token`, `notifier-hmac-key` or `database-url-notifier` by anyone else ([F1](security-review-T111.md#f1-high-accepted-o1-a-compromised-notifier-can-log-in-as-every-opted-in-student)). The goal is that nothing the notifier can open is left, and that the students whose passwords it held know.

1. Pause notifications (above).
2. Delete every notifications copy and turn those notifications off: `az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu notifications delete-all-copies --yes"`. One statement deletes all `notifier_vault` rows; the count is logged as `notify_copies_deleted`. Note the count: it is how many students had a copy. Their Telegram links stay.
3. Remove the notifier's access to the key (owner): delete the Key Vault Crypto User assignment of `id-unimcp-notifier-prod` on `notifier-vault-key` (`az role assignment list --scope <key id> -o table`, then `az role assignment delete --ids <id>`), and stop the notifier (`az containerapp update -n unimcp-notifier -g rg-unimcp-prod --min-replicas 0 --max-replicas 0`). Set `deployNotifier=false` in the next Infra run so it isn't recreated.
4. Keep the evidence: export the vault's `AuditEvent` rows and the notifier's logs for the period (Log Analytics keeps them only for its retention).
5. [Rotate the bot token](#rotating-the-bot-token), and rotate `database-url-notifier` (the role's password, `notifier-db-password`) and the [notifications key](#rotating-the-notifications-key) with a new version, disabling the old one at once (every copy is gone, so nothing needs a rewrap).
6. Tell every linked student (`telegram_links`; the copies are gone, so who had one can't be told apart afterwards), with a short message from the bot under the new token: change your GIU password from a university PC, and notifications are off until you turn them on again.
7. Only after the cause is found and fixed: restore the role assignment (Infra run with `deployNotifier` back on) and resume notifications. Students turn notifications on again the way they first did, which makes a new copy.

#### Before relying on the runbooks (owner, once the notifier is on)

These need production and weren't done in T126; tick them in [T126](../tasks/T126-notifications-monitoring-and-alerts.md#owner-checklist).

1. After the first Infra run with `notificationsLive` true, check the four `alert-unimcp-prod-notifier-*` rules exist and are enabled (`az monitor scheduled-query list -g rg-unimcp-prod -o table`).
2. Make each fire once: stop the notifier for 15 minutes (`down`); unwrap once by hand with your own account (`unwrap-by-other`, and `unwraps-above-expected` if you unwrap about 25 times in an hour); write a test `alert` line for an app rule (or set a webhook on a test bot). `budget-at-cap` is tested only on the emulator; leave it.
3. Rehearse [Rotating the notifier hmac key](#rotating-the-notifier-hmac-key) with a test student and no real messages.
4. Rehearse [Suspected notifier compromise](#suspected-notifier-compromise) steps 1 to 4 with only test students linked, then undo step 3.

## Backups

Production backups, kept 7 days in Switzerland North ([T065](../tasks/T065-daily-backups.md)). Both are defined in Bicep (`infra/modules/postgres.bicep`, `infra/modules/backup.bicep`, `infra/modules/storage.bicep`).

| What | How | Kept | Where | Cost |
|---|---|---|---|---|
| Postgres (`psql-unimcp-prod-<suffix>-r3`): users, vault, cache, jobs, settings | Flexible Server automatic backups: a daily full snapshot plus transaction logs, so any second of the window can be restored (point-in-time restore, PITR). Locally redundant; geo-redundant backup is off and can only be turned on when a server is created | 7 days | The server's backup storage, same region | Free up to the provisioned 32 GiB; about 11 MB used on 2026-12-21 |
| File share `files` on `stunimcpprod<suffix>` (`/data/files`: CMS originals, page images, archive files) | Azure Backup, snapshot tier: vault `rsv-unimcp-prod`, policy `unimcp-files-daily`, one share snapshot a day at 02:00 UTC | 7 days | Share snapshots in the storage account, registered in the vault | 5.50 USD a month protected-instance fee, plus changed data at 0.07 USD per GiB-month ([D15](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)) |
| The share itself | Share soft delete: a deleted share can be undeleted | 14 days (Azure Backup sets 14 when it protects a share) | Storage account | Only if a share is deleted |

Notes:

- Vault entries in backups stay useless without the students' tokens ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)).
- Azure Backup put a **CanNotDelete lock** (`AzureBackupProtectionLock`) on the storage account. It blocks deleting the storage account and the resource group until the owner removes it ([infra](../../infra/README.md#backups)).
- The storage firewall lets trusted Azure services in (`bypass: AzureServices`) so Azure Backup can take and restore snapshots. Everything else still comes only from the Container Apps subnet.
- Snapshots are crash-consistent copies of the share at that moment. Originals are content-addressed and never change, so a restored original matches its name.

### Restoring Postgres

PITR always creates a **new** server; the live one is untouched. Pick a time inside the last 7 days (UTC); the earliest is `az postgres flexible-server show -g rg-unimcp-prod -n <server> --query backup.earliestRestoreDate`.

```sh
az postgres flexible-server restore -g rg-unimcp-prod \
  -n psql-unimcp-restore-<yyyymmdd> --source-server psql-unimcp-prod-<suffix>-r3 \
  --restore-time 2026-12-21T19:35:20Z --zone 1
```

- Pin `--zone 1`: without a zone this subscription is refused B1ms in Switzerland North ([infra: Region](../../infra/README.md#region)).
- The new server keeps the source's network (private access in the Postgres subnet), roles (the admin login and `unimcp_app`) and passwords, so `database-url-admin` and `database-url-app` work with only the host changed. `verify-full` still passes: each server's certificate names its own host.
- Check it with `scripts/backup-restore-check.sh postgres <new server>`. It runs one execution of `unimcp-migrate` with the host swapped (writes nothing) and prints `alembic current`, `alembic heads` and the row count of every table on both servers, then exits non-zero unless the restored server is at head.
- To **use** the restored data, the simplest way is to copy the needed rows back into the live server. Switching production to the new server means pointing the Key Vault secrets `database-url-admin` and `database-url-app` at it and restarting the apps, and also making the template target it: restore under the next revision name (`psql-unimcp-prod-<suffix>-r4`) and set `postgresServerNameRevision` to `r4` in `production.bicepparam`, or the next infra deployment keeps targeting the old server ([infra](../../infra/README.md)). This switch has not been tested.
- Delete a server that was only a test: `az postgres flexible-server delete -g rg-unimcp-prod -n <new server> --yes`. A B1ms server costs about 0.03 USD an hour while it exists.

### Restoring files

List the recovery points, then restore whole folders or single files from one. Item-level restore to a folder on the same share:

```sh
az backup recoverypoint list -g rg-unimcp-prod --vault-name rsv-unimcp-prod \
  -c "storagecontainer;Storage;rg-unimcp-prod;stunimcpprod<suffix>" -i files \
  --backup-management-type AzureStorage --workload-type AzureFileShare -o table

az backup restore restore-azurefiles -g rg-unimcp-prod --vault-name rsv-unimcp-prod \
  -c "storagecontainer;Storage;rg-unimcp-prod;stunimcpprod<suffix>" -i files \
  --rp-name <recovery point> --restore-mode AlternateLocation \
  --target-storage-account stunimcpprod<suffix> --target-file-share files \
  --target-folder restore-<yyyymmdd> --resolve-conflict Overwrite \
  --source-file-type File --source-file-path originals/<sha256>.<ext>
```

- The files land directly in the target folder (`/data/files/restore-<yyyymmdd>/<sha256>.<ext>`). Use `--source-file-type Directory` for a folder, or `--restore-mode OriginalLocation` (no target options) to put files back in place.
- A whole-share restore: `az backup restore restore-azurefileshare` with the same container, item and recovery point, `--restore-mode OriginalLocation --resolve-conflict Overwrite`.
- Check them with `scripts/backup-restore-check.sh hash originals/<file> restore-<yyyymmdd>/<file>`: SHA-256 from inside the worker, since the firewall keeps the share closed to other networks. An original's hash must equal its file name.
- Move the files where they belong, then remove the scratch folder from the worker: `az containerapp exec -n unimcp-worker -g rg-unimcp-prod --command "rm -r /data/files/restore-<yyyymmdd>"`.
- A deleted share: undelete it within 14 days (`az storage share-rm restore`), before restoring from a snapshot.

### Restores and deleted students

A student's deletion request removes their rows from the live database. Backups keep those rows until they age out, at most 7 days later, which the privacy page's retention window covers ([P08](../prd/P08-privacy-and-trust.md)). If a restore brings back data from before a deletion, the deletion must be done again on the restored data before it goes live. Check the deletion requests made since the restore point.

### Restore test

Run on production on 2026-12-21, into temporary targets ([T065](../tasks/T065-daily-backups.md)):

- **Postgres:** PITR to 19:35:20 UTC into `psql-unimcp-restoretest-kdjza` took **7 min 11 s** (to `Ready`). The check (execution `unimcp-migrate-shctfhu`, about 2 min) showed `alembic current` 0016 (head) = `alembic heads`, and the row counts of all 17 public tables equal to production (for example `files` 26, `file_pages` 931, `search_docs` 74, `jobs` 49). The server was then deleted.
- **Files:** item-level restore of one PDF and one ZIP original from the first recovery point to `restore-test-20261221` took **33 s** (backup job). Their SHA-256 matched the originals and their content-addressed names. The scratch folder was then removed. There were no page images yet (rendered on demand, [D12](../tdr/D12-keep-originals-render-on-demand.md)); a page image restores the same way.

Repeat the test after any change to the backup setup, and before the student launch if the setup changed since.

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

   Add `-e GIU_ARCHIVE_MAX_GB=20` to change the size limit (decimal GB, default `10`). Each file also has the per-file limit of CMS downloads ([P04](../prd/P04-file-reading.md) R13, owner 2026-12-20): `MAX_DOWNLOAD_BYTES` (bytes, default `104857600`, 100 MB), read from the `app` container's environment like the web's; a larger file is skipped and listed under "Skipped" with its size.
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

What the import does, in order: it checks the map, walks the folder (links are skipped, not followed), adds up the size of every file and refuses the folder if it is over the limit, then skips each mapped file of an accepted type that is over the per-file limit (`MAX_DOWNLOAD_BYTES`; it is not hashed, stored or queued), hashes the others (SHA-256) and compares them with the archive entries already imported:

- **Unchanged** (same path, same content): nothing is stored or queued. If the map now gives its folder another course, kind or semester, the entry gets the new labels.
- **Moved** (content already imported at a path no longer in the folder): the entry keeps its id, file and processed pages; only its path and labels change. Nothing is processed again.
- **New** (content not seen at a path that is gone): the original is stored once as `originals/<sha256>.<ext>` on the file store, the archive entry is recorded with the course, kind and year or semester, and one `extract` job is queued per new content. Identical files share one stored original and one job.
- **Changed** (same path, other content): the old version is removed (as below), then the file is imported as new.
- **Removed** (an imported path no longer in the folder): its entry is deleted and, when no other path or CMS file has the same content, its file row, jobs, page text, page images and original ([T075](../tasks/T075-archive-storage.md) Q2).

New files are imported before old versions are removed, so content that is still in the folder under another path is kept and not processed again. Entries are never removed for a file that is still in the folder but could not be read, was over the per-file limit, or whose top-level folder was dropped from `archive-map.yaml`: the report lists the latter under "Kept"; delete the files from the folder to remove them. A file the store could not delete (a volume error) is listed under "Could not be deleted from the file store"; its rows are gone, so delete the listed paths from the `filestore` volume by hand.

Accepted types are those of CMS file reading ([P04](../prd/P04-file-reading.md)): PDF, PPTX, DOCX, XLSX, Jupyter notebooks, plain text and code, images and ZIP. Lecture notes and semester content that also exist on the CMS are imported too; [T080](../tasks/T080-archive-duplicate-hiding.md) hides the duplicates.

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
  CSEN 401 Exams/scan.pdf: over the per-file limit: 150000000 bytes, limit 104857600 bytes (MAX_DOWNLOAD_BYTES)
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
| 401 spike (`cms_auth_rejected_spike` alert) | Check whether the CMS changed its login; the no-retry rule already limits lockouts |
| CMS errors spike (`cms_errors_spike` alert) | Check whether the CMS is down or slow; if the university may see us as the cause, turn on the kill switch |
| Blocked request (`cms_request_blocked` alert) | A bug: find the code that built the request from the `cms_request_blocked` lines and fix it; nothing left the server |
| Blocked portal request (`portal_request_blocked` alert) | The same for the student portal: find the code from the `portal_request_blocked` lines and fix it; nothing left the server |
| Suspected secret leak | Rotate server keys; revoke all tokens (students reconnect); assess what leaked |
| Parser breakage (`cms_layout_changed` alert) | See [Parser breakage](#parser-breakage) |
| CMS down | Nothing to do; tools return `cms_unavailable` |
| Stop every student notification | `mcp-giu kill-switch --notifications on` ([Notifications switch](#notifications-switch)) |
| An app shows file replies badly because of the images | `mcp-giu kill-switch --images on` ([Lecture images switch](#lecture-images-switch)) |
| Bot token leaked, or a webhook set on the bot (`notify_webhook_set`, `notify_poll_conflict`) | [Leaked bot token](#leaked-bot-token) |
| Unwraps by someone else, or more than the notifier asked for (`alert-unimcp-prod-notifier-unwrap-by-other`, `…-unwraps-above-expected`) | [Suspected notifier compromise](#suspected-notifier-compromise) |
| Notifier down or behind (`…-notifier-down`, `…-budget-at-cap`) | [Notifier alerts](#notifier-alerts) |

## Known risks

From the plan. Only the beta will tell.

| Risk | Mitigation |
|---|---|
| The CMS may slow down or block one IP serving hundreds of students (only 10 logins were tested) | Global request cap, shared file cache, one reused session per user, beta before the public launch |
| The university notices the traffic and blocks the server or objects. **Decided: IT is not contacted**, so there is no prior approval (accepted risk) | Kill switch, polite rate limits, read-only allow-list, small beta first |
| The CMS changes its HTML | Parser checks and alerts, synthetic fixtures make fixes quick |
| The volume grows, because original downloads are kept ([D12](../tdr/D12-keep-originals-render-on-demand.md)) | A metric alert on the share's size ([file cache size](#file-cache-size)); move files to object storage when needed ([D05](../tdr/D05-postgres-storage-and-search.md#open-points)) |

## Launch checklist

Before making the repo public and opening production (M8). Checked against production on 2026-12-23; the evidence and the owner's actions are in the [T069 launch record](../tasks/T069-production-deployment.md#launch-record-2026-12-23).

- [x] Security review of the vault, OAuth, login limiter, allow-list and logging code ([security](security.md)): [T066 report](security-review-T066.md), closed with the cleanup on 2026-12-23.
- [x] Full git history scanned for secrets and personal data; fixtures confirmed synthetic ([T066 report](security-review-T066.md#verified-as-expected)).
- [x] Repository made public only after the two items above ([T067](../tasks/T067-make-repo-public.md)).
- [x] Hosting provider chosen (Azure, [D15](../tdr/D15-azure-container-apps-hosting.md)); domain bought (`unimcp.online`); HTTPS working, with the server on `connect.giu.unimcp.online` (`serverDomainStage = 'live'`, 2026-12-22, [T068](../tasks/T068-domain-and-https.md)) before any student connects ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)).
- [x] Production deployed ([T064](../tasks/T064-staging-deployment.md), [Deployment](#deployment)); backups running; a restore tested ([T065](../tasks/T065-daily-backups.md)).
- [ ] Monitoring, alerts (every channel, [wiring](#wiring-the-channels-at-deploy-time)) and the kill switch tested on production with only the owner's account. Alerts fire and reach the action group; email is the only live channel; the kill switch was never flipped on production.
- [x] Public website live on the domain ([Website](#website), M13), with the privacy and terms pages ([design-system](design-system.md#privacy-page), [P08](../prd/P08-privacy-and-trust.md)) and the support contact set. The bare domain `unimcp.online` has a valid certificate and redirects to the website (`301`) since 2026-12-23 ([T108](../tasks/T108-website-custom-domain.md)).
- [x] Get-started guides published on the website ([T071](../tasks/T071-student-guide.md)).
- [ ] Works end to end from the Claude mobile app; Claude web and desktop, ChatGPT, VS Code, Cursor and Claude Code checked ([T072](../tasks/T072-client-compatibility-check.md)). Checked by the owner before the server moved to `connect.giu.unimcp.online`; one full flow on the new address is left.
- [ ] Beta group chosen and onboarded before opening to all.
