# infra: Azure deployment (production)

Bicep for the stack in [D15](../docs/tdr/D15-azure-container-apps-hosting.md), built in [T064](../docs/tasks/T064-staging-deployment.md). The owner chose on 2026-12-21 to deploy production directly, with no separate staging environment.

| File | What it makes |
|---|---|
| `main.bicep` | Everything below, in one resource group. `environmentName` (`prod`) goes into every name, so another environment can be added with its own parameter file. Names use the generic `unimcp` prefix ([Naming](#naming)). Also the Azure DNS zone `unimcp.online` (`dnsZoneName`) and the server's records `CNAME` and `TXT asuid.` ([Custom domain](#custom-domain)) |
| `production.bicepparam` | Production: `rg-unimcp-prod`, Switzerland North ([Region](#region)), web 1/1 replicas, worker 1/1 (always on), file share quota 100 GiB with an alert at 50 GiB, the bot username `mcpuni_bot`, and the notifier's two switches `notifierSecretsReady` and `deployNotifier`, both on, with its key settings `notifierPublicKey` and `notifierKeyVersion` from `notifier-key` ([Notifier](#notifier)) |
| `modules/network.bicep` | VNet `vnet-unimcp-prod` (`10.40.0.0/24`): ACA subnet `10.40.0.0/27` with the Storage service endpoint, Postgres subnet `10.40.0.32/28` (delegated), private DNS zone |
| `naming.bicep` | The `unimcp` prefix, `<suffix>` and the Postgres server name, shared by `main.bicep` and `postgres-name.bicep` |
| `postgres-name.bicep` | Creates nothing: outputs the Postgres server name `main.bicep` will use. `scripts/azure-bootstrap.sh foundation` deploys it to check whether that exact server exists |
| `modules/postgres.bicep` | `psql-unimcp-prod-<suffix>-r3` (the `-r3` comes from `postgresServerNameRevision`): B1ms, PostgreSQL 18, 32 GiB, availability zone 1 (pinned), private access only, 7-day backups, database `unimcp`, admin login `unimcp` |
| `modules/storage.bicep` | `stunimcpprod<suffix>`: Standard LRS, SMB share `files`, share soft delete 14 days, firewall open only to the ACA subnet and trusted Azure services (Azure Backup) |
| `modules/backup.bicep` | Recovery Services vault `rsv-unimcp-prod` (LRS), policy `unimcp-files-daily` (a share snapshot a day at 02:00 UTC, kept 7 days) and the share `files` protected under it ([Backups](#backups)) |
| `modules/keyvault.bicep` | `kv-unimcp-prod-<suffix>` (RBAC, purge protection, `AuditEvent` logs to Log Analytics) and one identity per app, `id-unimcp-web-prod`, `id-unimcp-worker-prod` and `id-unimcp-migrate-prod`, each with Key Vault Secrets User on its own secrets only: web `database-url-app` and `hmac-key`, worker `database-url-app`, migrate `database-url-admin` and `app-db-password` (T066 F2). The notifier ([Notifier](#notifier)): identity `id-unimcp-notifier-prod`, the key `notifier-vault-key` (RSA 2048, not exportable; Key Vault Crypto User for the notifier only, on that key only; Key Vault Reader for the owner on that key only, to read its public part) and, with `notifierSecretsReady`, read access to `database-url-notifier`, `telegram-bot-token` and `notifier-hmac-key` (and migrate to `notifier-db-password`). It never creates or changes a secret's value. The role assignments need the owner (`deployRoleAssignments` and `grantSecretAccess`, which the `secrets` step sets) |
| `modules/environment.bicep` | Log Analytics `log-unimcp-prod-<suffix>` (0.15 GB a day, 30 days) and ACA environment `cae-unimcp-prod` (Consumption only), with the share as storage `files` |
| `modules/apps.bicep` | `unimcp-web` (external ingress on 8000, probes on `/healthz`, `SITE_URL` from `siteUrl`, empty meaning the Static Web App's default address, [T107](../docs/tasks/T107-server-links-to-website.md)), `unimcp-worker` (no ingress, only the app database URL, no `GIU_*`) and the manual job `unimcp-migrate` (`mcp-giu migrate`: the migrations as the admin, then the DML-only role `unimcp_app` that web and worker connect as). Each uses its own identity; the container secret is still called `database-url`. With `deployNotifier` and the key settings, also `unimcp-notifier` (`mcp-giu notifier`, 0.25 vCPU, 0.5 GiB, 1/1 replicas, no ingress, only the notifier's three secrets), and `web` then gets `NOTIFICATIONS_ENABLED=true` with the notifications public key |
| `modules/alerts.bicep` | Action group `ag-unimcp-prod` (email), the log alert on `event == "alert"` (created with `skipQueryValidation`, see [Troubleshooting](#troubleshooting)) and the file share size alert. While the notifier runs (`notificationsLive`), also its four log alerts `alert-unimcp-prod-notifier-*`, with the queries in `modules/notifier-alerts/` ([Notifier](#notifier)) |
| `modules/dashboard.bicep` | The owner's dashboard, the shared Azure Monitor Workbook "GIU MCP - Overview" ([operations: owner dashboard](../docs/engineering/operations.md#owner-dashboard)), with its queries and longer texts in `modules/dashboard/`. Free, and shows totals only |
| `modules/site.bicep` | The website ([D17](../docs/tdr/D17-static-website-on-azure-static-web-apps.md)): Static Web App `swa-unimcp-prod` (Free, `siteLocation`, East US 2) and its deploy identity `id-unimcp-site-deploy` with two federated credentials for the `website` environment (`github-website`, `github-website-ids`) and Contributor on the Static Web App only. The role assignment needs the owner, like the foundation's |
| `modules/managed-certificate.bicep` | The ACA managed certificate `unimcp-web-<label>` (for example `unimcp-web-connect-giu`) for the server's custom hostname, validated by `CNAME`, in the environment `cae-unimcp-prod`. Deployed only at `serverDomainStage = 'hostname'` ([Custom domain](#custom-domain)) |

`<suffix>` is five characters derived from the resource group and the location, so names stay the same on every deployment to that region and never collide with a deleted vault or workspace in another region.

The workflows that use it:

- `.github/workflows/ci.yml` (job `publish`): on each push to `main`, after every check has passed, pushes `ghcr.io/pierreofficial/mcp-giu:<commit SHA>`.
- `.github/workflows/deploy.yml`: after that, waits for the owner's approval in the `production` environment, then checks that only the notifier can unwrap with `notifier-vault-key` (`scripts/check_notifier_key_access.py`), runs `unimcp-migrate`, updates `unimcp-web`, checks `/healthz` and updates `unimcp-worker` and, once it exists, `unimcp-notifier`. Run it by hand with an older SHA to roll back; if a migration was added since, use the `az containerapp update` commands in [operations](../docs/engineering/operations.md#commands) instead.
- `.github/workflows/infra.yml` (manual): what-if of this folder against production, then deploys it if `apply` is ticked, then runs the same key check.
- `.github/workflows/site.yml`: builds `site/` and deploys it to `swa-unimcp-prod` as `id-unimcp-site-deploy` in the `website` environment ([operations: website](../docs/engineering/operations.md#website)). Skipped until the repository variable `SITE_AZURE_CLIENT_ID` is set ([Website](#website)).

Both server deploy workflows are skipped until the repository variable `AZURE_CLIENT_ID` is set (step 9 below).

## Owner setup, in order

Only the owner does these; an agent must not. Run them in [Azure Cloud Shell](https://shell.azure.com) (Bash), which has the Azure CLI and `python3`, or on a machine with both and `az login` as the subscription owner. Git Bash on Windows works too ([Running from Git Bash on Windows](#running-from-git-bash-on-windows)). The script doesn't need `jq`.

1. **Merge to `main`** and wait for CI. Its `publish` job pushes the first image. Note the commit SHA (`git rev-parse origin/main`).
2. **Make the image public:** GitHub → your profile → Packages → `mcp-giu` → Package settings → Change visibility → Public. ACA pulls it without credentials.
3. **Get the script:**

   ```sh
   git clone https://github.com/pierreofficial/mcp-giu.git && cd mcp-giu
   export ALERT_EMAIL=you@example.com   # gets the service alerts and the budget emails; with alertPush, also the Azure account for app push
   ```

4. **Resource providers, region check and resource group** (`rg-unimcp-prod`, Switzerland North). It stops before creating anything if `list-skus` shows the subscription can't create PostgreSQL 18 on Standard_B1ms in the region ([Region](#region)):

   ```sh
   scripts/azure-bootstrap.sh providers
   ```

5. **Deploy identity:** `id-unimcp-deploy-prod`, Contributor on the resource group, and two federated credentials for the `production` environment, because GitHub can send either subject: `github-production` for `repo:pierreofficial/mcp-giu:environment:production` and `github-production-ids` for the immutable-ID form `repo:pierreofficial@<owner ID>/mcp-giu@<repo ID>:environment:production` (the script looks the IDs up from GitHub's public API, or takes `GITHUB_OWNER_ID` and `GITHUB_REPOSITORY_ID`):

   ```sh
   scripts/azure-bootstrap.sh identity
   ```

6. **Foundation and secrets:** network, Postgres, storage, Key Vault, Log Analytics, environment and alerts, with the role assignments Contributor can't make. Then the Key Vault secrets `postgres-admin-password`, `hmac-key`, `database-url-admin` (the admin, for `migrate`), `app-db-password` and `database-url-app` (the role `unimcp_app`, for web and worker), both URLs with `?sslmode=verify-full` against the Azure roots in the image; then each app's identity gets read access to its own secrets. The values are generated on your machine, go straight to Key Vault, and are never printed:

   ```sh
   scripts/azure-bootstrap.sh foundation   # runs the region check again first
   scripts/azure-bootstrap.sh secrets
   ```

7. **Apps:** `unimcp-web`, `unimcp-worker` and `unimcp-migrate` at the SHA from step 1, then the migrations. It prints the address; open `https://<address>/healthz` and expect `{"status": "ok"}`.

   ```sh
   scripts/azure-bootstrap.sh apps <commit-sha>
   ```

8. **Budget:** a monthly subscription budget, 60 USD (owner decision 2026-12-21), with emails at 50, 80 and 100 % of actual cost and 100 % of the forecast. It only warns; nothing stops.

   ```sh
   scripts/azure-bootstrap.sh budget 60
   ```

9. **GitHub:** print the IDs, then in the repository settings:

   ```sh
   scripts/azure-bootstrap.sh github
   ```

   - **Settings → Secrets and variables → Actions → Variables:** add `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `ALERT_EMAIL` as repository variables. They are IDs, not secrets. Setting `AZURE_CLIENT_ID` turns the deploy workflows on.
   - **Settings → Environments → New environment `production`:** tick *Required reviewers* and add yourself, and limit *Deployment branches* to `main`. With no staging, this approval is the gate before every deploy. Azure only trusts jobs that run in this environment.

10. **Alert channels:** add SMS, Telegram or WhatsApp to the action group if wanted ([operations: wiring the channels](../docs/engineering/operations.md#wiring-the-channels-at-deploy-time)). Email is already there.

`scripts/azure-bootstrap.sh all <commit-sha>` runs steps 4–7 and 9 in one go. Every step can be run again: it keeps existing secrets and the Postgres password.

If `foundation` fails partway, fix the cause and run it again. Once the Key Vault exists, the generated Postgres password is stored there as `postgres-admin-password`, even when the deployment fails. A later run with no server yet reuses that stored value, so the server always gets the password in Key Vault. "No server" means no server with the exact name the template uses (`infra/postgres-name.bicep` gives it); another server in the resource group doesn't count.

Then the checks in T064 step 11 and the Claude web check in step 12, with the owner's own CMS account only.

### Website

Done for production on 2026-12-21 ([T103](../docs/tasks/T103-website-scaffold-and-deploy.md)). To redo it, for example in a new resource group:

1. Deploy `main.bicep` as the subscription owner with `deployRoleAssignments=true` (as `foundation` does), so the Contributor role on the Static Web App is assigned. The `infra.yml` workflow can't assign roles.
2. **Settings → Environments → New environment `website`:** no required reviewers (the site deploys on merge, T103 Q2). Pull requests deploy previews from it, so leave *Deployment branches* open.
3. **Settings → Secrets and variables → Actions → Variables:** add `SITE_AZURE_CLIENT_ID`, the `siteDeployClientId` output of the deployment. It turns the site's deploy jobs on. No deployment token goes into GitHub: the workflow reads it at run time.

## Notifier

Opt-in Telegram notifications ([D18](../docs/tdr/D18-opt-in-notifications-key-and-background-checks.md), [T124](../docs/tasks/T124-notifier-infrastructure.md); how it runs: [operations: Notifier](../docs/engineering/operations.md#notifier)). It goes live in three steps, so nothing references a secret that doesn't exist yet and no app runs a command the image doesn't have.

**Now (this PR):** an Infra run creates the identity `id-unimcp-notifier-prod` and the key `notifier-vault-key`, and gives `web` the setting `TELEGRAM_BOT_USERNAME=mcpuni_bot`. Nothing else changes; no app is added.

**1. After [T113](../docs/tasks/T113-notifications-data-model.md) is deployed** (its `migrate` creates `unimcp_notifier`), the owner:

1. Stores the bot token from BotFather, from their own machine (paste it into `token.txt` with an editor, so it isn't in the shell history). Bicep and the scripts never set it:

   ```sh
   az keyvault secret set --vault-name kv-unimcp-prod-kdjza -n telegram-bot-token --file token.txt -o none && rm token.txt
   ```

2. Runs `scripts/azure-bootstrap.sh secrets`. It keeps every existing secret and adds `notifier-hmac-key` (32 random bytes), `notifier-db-password` and `database-url-notifier` (the role `unimcp_notifier`, `verify-full`), never printed. Because `telegram-bot-token` now exists, it then gives the notifier's identity its three secrets, migrate `notifier-db-password`, the notifier Key Vault Crypto User on `notifier-vault-key`, and you Key Vault Reader on that key (for step 2.1).
3. Merges a PR that sets `notifierSecretsReady = true` in `production.bicepparam`, runs Infra (what-if, then `apply`), then Deploy (or `az containerapp job start -n unimcp-migrate -g rg-unimcp-prod`): `migrate` now has `NOTIFIER_DB_PASSWORD` and sets the role's password.

**2. After [T117](../docs/tasks/T117-notifier-service-and-scheduler.md) is in the deployed image** (`mcp-giu notifier` exists), the owner:

1. Runs `scripts/azure-bootstrap.sh notifier-key` (read-only). It prints `notifierPublicKey`, the public part of `notifier-vault-key` as one line of base64 DER, and `notifierKeyVersion`, its current version. Neither is a secret: the private part never leaves Key Vault. Reading the key needs the owner's Key Vault Reader on `notifier-vault-key`, which `secrets` creates; if `notifier-key` fails with `ForbiddenByRbac` on `keys/read`, the last `secrets` run predates that role: run `secrets` again (it keeps every secret), then `notifier-key`.
2. Merges a PR that sets `deployNotifier = true` and those two lines in `production.bicepparam`.
3. Runs Infra without `apply` and checks that the what-if shows only `unimcp-notifier` being created, the notifier's four alert rules (below) being created and, on `unimcp-web`, only `NOTIFIER_PUBLIC_KEY`, `NOTIFIER_KEY_VERSION` and `NOTIFICATIONS_ENABLED=true` being added. Then runs it with `apply`; the output `notificationsLive` is `true`. From then on Deploy moves the notifier to each new image.

`deployNotifier` does nothing without both key settings (`notificationsLive` stays `false`): `web` would refuse to start with notifications on and no key, and the notifier refuses to start unless the key is the public part of that version of `notifier-vault-key` (T114, [T111 F8](../docs/engineering/security-review-T111.md)). So the notifier and `NOTIFICATIONS_ENABLED` in `web` always come and go together.

The notifier's four log alerts ([T126](../docs/tasks/T126-notifications-monitoring-and-alerts.md), [operations: Notifier alerts](../docs/engineering/operations.md#notifier-alerts)) come and go with it too: `alert-unimcp-prod-notifier-down`, `-budget-at-cap`, `-unwrap-by-other` and `-unwraps-above-expected`, on the same workspace and action group as the other alerts. So the what-if of step 2.3 also shows these four `Microsoft.Insights/scheduledQueryRules` being created (about $4 a month in all). While `notificationsLive` is `false` they don't exist and a what-if shows no change from them.

The notifier gets `DATABASE_URL` (`database-url-notifier`), `TELEGRAM_BOT_TOKEN`, `NOTIFIER_HMAC_KEY`, `NOTIFIER_VAULT_KEY_ID` and `AZURE_CLIENT_ID` (its identity), `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION`, `SITE_URL` (the same as `web`'s, for the `/help` link), and the rate caps `GIU_CMS_GLOBAL_RPS` and `GIU_PORTAL_GLOBAL_RPS` (the same as `web`'s; the only `GIU_*` variables it accepts) with its own share `NOTIFY_CMS_RPS` and `NOTIFY_PORTAL_RPS` (`notifyCmsRps` and `notifyPortalRps`, 2.5 by default; [T116](../docs/tasks/T116-shared-rate-budget.md)). Its Key Vault Crypto User role is on `notifier-vault-key` only, not on the vault.

**After rotating `notifier-vault-key`**, run `notifier-key` again and deploy the new version: the notifier rewraps the copies at start-up ([operations: Notifier](../docs/engineering/operations.md#notifier)).

**Checks** (T124 acceptance criteria; record the results in the task):

- `az containerapp show -n unimcp-notifier -g rg-unimcp-prod --query "{ingress: properties.configuration.ingress, secrets: properties.configuration.secrets[].keyVaultUrl}"`: no ingress, and only `database-url-notifier`, `telegram-bot-token` and `notifier-hmac-key`.
- From `web`, `unwrapKey` is refused: in `az containerapp exec -n unimcp-web -g rg-unimcp-prod`, get a token for `https://vault.azure.net` from the managed identity endpoint with `id-unimcp-web-prod`'s client ID and POST to `<key URI>/<version>/unwrapkey?api-version=7.4`; expect 403 `Forbidden`.
- The key check fails on a test assignment: give `id-unimcp-web-prod` Key Vault Crypto User on the key (`az role assignment create --assignee <web principal ID> --role "Key Vault Crypto User" --scope <key resource ID>`), run Infra without `apply` and see the last step fail naming it, then delete the assignment and run it again.

**To turn it off:** set `deployNotifier = false`, which also takes `NOTIFICATIONS_ENABLED` off `web`, and delete the app (`az containerapp delete -n unimcp-notifier -g rg-unimcp-prod`; Infra runs in incremental mode, so it doesn't delete it), or just pause it with `mcp-giu kill-switch --notifications on` ([operations](../docs/engineering/operations.md#notifications-switch)).

## Custom domain

The MCP server's own hostname, `connect.giu.unimcp.online` ([T068](../docs/tasks/T068-domain-and-https.md)). The domain `unimcp.online` is generic, one subdomain per university (owner, 2026-12-22): GIU's website is `giu.unimcp.online` ([T108](../docs/tasks/T108-website-custom-domain.md)) and the bare domain redirects to it.

Three parameters in `production.bicepparam`:

| Parameter | Value | Meaning |
|---|---|---|
| `dnsZoneName` | `unimcp.online` | The Azure DNS zone, created by hand on 2026-12-22 and adopted as it is (location `global`, tag `app=unimcp`): a what-if shows `NoChange` for it. Empty means no zone and no custom domain |
| `serverHostLabel` | `connect.giu` | The server's host inside the zone. The records, the certificate name (`unimcp-web-connect-giu`), the binding and `PUBLIC_URL` all come from it |
| `serverDomainStage` | `off`, `dns`, `hostname` or `live` | How far the rollout has gone, below |

ACA adds a custom hostname in two steps: the hostname first, with no certificate, then the certificate's binding once the managed certificate is issued ([managed certificates](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-managed-certificates)). So each stage is one Infra run, and each only adds to the one before:

| Stage | Adds | `PUBLIC_URL` |
|---|---|---|
| `off` | Nothing (the zone only, if `dnsZoneName` is set) | The default address |
| `dns` | `CNAME connect.giu` → `unimcp-web`'s default address, and `TXT asuid.connect.giu` → the environment's custom domain verification ID | The default address |
| `hostname` | The hostname on `unimcp-web` with binding `Disabled`, and the managed certificate. ACA checks both records over public DNS when the hostname is added, so the name servers must be delegated first. The deployment waits for the certificate (usually a few minutes, up to about 20) | The default address |
| `live` | The certificate bound with SNI | `https://connect.giu.unimcp.online` |

Going back from `live` unbinds the hostname and switches `PUBLIC_URL` back, which breaks every connector again. A new environment starts at `off` or `dns`, never `live`.

What-if can't show the changes to `unimcp-web` or the certificate: their module gets values from other modules' outputs, so ARM reports it as `Ignore` (nested deployment short-circuited). It shows the zone and the records. Check the rest with `az` after the apply.

### Rollout

The owner runs each step; each stage change is a one-line PR to `production.bicepparam`, then **Actions → Infra** (what-if, then again with `apply`).

1. **`dns`** (what `main` has after T068 merges). What-if: the zone `NoChange`, `CNAME/connect.giu` and `TXT/asuid.connect.giu` `Create`. Apply.
2. **Check the delegation.** At Spaceship, the name servers are the zone's four (the `dnsNameServers` output). Then, from outside Azure:
   ```powershell
   nslookup -type=NS unimcp.online 8.8.8.8                 # ns1-08.azure-dns.com …
   nslookup -type=CNAME connect.giu.unimcp.online 8.8.8.8   # unimcp-web.<env domain>
   nslookup -type=TXT asuid.connect.giu.unimcp.online 8.8.8.8
   ```
   The `TXT` value must equal `az containerapp env show -n cae-unimcp-prod -g rg-unimcp-prod --query properties.customDomainConfiguration.customDomainVerificationId -o tsv`.
3. **`hostname`.** Apply, then check:
   ```powershell
   az containerapp hostname list -n unimcp-web -g rg-unimcp-prod -o table          # connect.giu.unimcp.online, Disabled
   az containerapp env certificate list -n cae-unimcp-prod -g rg-unimcp-prod --managed-certificates-only -o table   # unimcp-web-connect-giu, Succeeded
   ```
   If the certificate failed (usually DNS not propagated yet), wait and run the apply again.
4. **`live`.** Apply, then check:
   ```powershell
   az containerapp hostname list -n unimcp-web -g rg-unimcp-prod -o table          # SniEnabled
   curl.exe -sI https://connect.giu.unimcp.online/healthz                           # 200, with strict-transport-security
   curl.exe -s https://connect.giu.unimcp.online/.well-known/oauth-authorization-server   # "issuer": "https://connect.giu.unimcp.online/"
   curl.exe -sI http://connect.giu.unimcp.online/healthz                            # 301 to https
   ```
   Then add the connector again at `https://connect.giu.unimcp.online/mcp`: the old address no longer passes the host check on `/mcp`.
5. **Right after `live`,** change the site's `SERVER_URL` (`site/src/config.ts`) to `https://connect.giu.unimcp.online` ([T108](../docs/tasks/T108-website-custom-domain.md) step 4), so the site shows the working address.

`deploy.yml` only changes the image, and checks `/healthz` on the default address, which keeps working, so deploys keep the binding. The certificate renews itself while the `CNAME` points at `unimcp-web` ([operations: hosting](../docs/engineering/operations.md#hosting)).

## Website domain

The website's hostnames ([T108](../docs/tasks/T108-website-custom-domain.md)): `giu.unimcp.online`, and the bare `unimcp.online` redirecting to it. In the same zone as the server's, with these parameters:

| Parameter | Value | Meaning |
|---|---|---|
| `siteHostLabel` | `giu` | The site's host inside `dnsZoneName`. Empty: no website domain |
| `siteDomainStage` | `off`, `subdomain` or `apex` | How far the rollout has gone, below |
| `siteApexValidationToken` | The bare domain's token | Public in DNS, not a secret. Empty: no `TXT` record |
| `apexTxtValues` | Other `TXT @` values: Google Search Console's `google-site-verification=…` ([T131](../docs/tasks/T131-connector-name-and-logo.md)) | Public in DNS, not secrets. Bicep owns the whole `TXT @` record set, so a value added by hand and not listed here is removed by the next apply |

| Stage | Adds |
|---|---|
| `off` | Nothing |
| `subdomain` | `CNAME giu` → `swa-unimcp-prod`'s default address, then the custom domain `giu.unimcp.online` (`cname-delegation`). Static Web Apps validates the `CNAME` when the domain is added, then issues the certificate within minutes. It is also the default domain, so the app's other addresses redirect to it |
| `apex` | An alias `A` record at `@` pointing at `swa-unimcp-prod`, and `TXT @` and `TXT _dnsauth` holding `siteApexValidationToken` (`TXT @` also holds `apexTxtValues`, in any stage) |

The bare domain's custom domain itself isn't in Bicep: with `dns-txt-token` the deployment would wait for a validation that needs the token the new resource hasn't returned yet ([static-web-apps#608](https://github.com/Azure/static-web-apps/issues/608)). It is added by hand once, before the `apex` stage; an incremental deployment leaves it alone.

The redirect is in Bicep: `isDefault: true` on the `giu.unimcp.online` custom domain, the same setting as the portal's "Set default". It must stay there, because a deployment without it clears the setting and the bare domain stops redirecting ([T152](../docs/tasks/T152-small-fixes.md)). Azure accepts the property, but no published API version declares it, so `main.bicep` turns off Bicep's warning BCP037 for that line.

Nothing here costs money: Static Web Apps custom domains and certificates are free (the Free plan allows 2, which these use up), and DNS record sets in an existing zone only add query charges of cents. No new role: the Infra identity is already Contributor on the resource group, which the manual step also needs.

### Rollout

1. **`subdomain`** (a PR to `production.bicepparam`). What-if: `CNAME/giu` and `staticSites/customDomains giu.unimcp.online` `Create`, nothing else. Apply, then:
   ```powershell
   az staticwebapp hostname show -n swa-unimcp-prod -g rg-unimcp-prod --hostname giu.unimcp.online --query status -o tsv   # Ready
   curl.exe -sI https://giu.unimcp.online/       # 200, the site's headers, a valid certificate
   ```
2. **The site's address** (a PR): `SITE_URL` in `site/astro.config.mjs` and `siteUrl` in `production.bicepparam` become `https://giu.unimcp.online`. Merge only after step 1 checks out; the Site workflow redeploys the site, then run Infra with `apply` so `unimcp-web` and the notifier get the new `SITE_URL`. Check `curl.exe -sI https://connect.giu.unimcp.online/privacy` → `location: https://giu.unimcp.online/privacy`.
3. **The bare domain, by hand** (Contributor on `rg-unimcp-prod`):
   ```powershell
   az staticwebapp hostname set -n swa-unimcp-prod -g rg-unimcp-prod --hostname unimcp.online --validation-method dns-txt-token --no-wait
   az staticwebapp hostname show -n swa-unimcp-prod -g rg-unimcp-prod --hostname unimcp.online --query validationToken -o tsv   # repeat until not empty
   ```
4. **`apex`** (a PR setting `siteDomainStage = 'apex'` and `siteApexValidationToken` to that token). What-if: `A/@`, `TXT/@` and `TXT/_dnsauth` `Create`. Apply, then wait until the `hostname show` above says `Ready` (minutes to 72 hours). `nslookup -type=TXT unimcp.online 8.8.8.8` shows the token. Bicep owns the whole `TXT @` record set: any other `TXT` value the bare domain needs later (SPF, another verification) goes into `main.bicep` next to the token, or the next apply removes it. Once `Ready`, `curl.exe -sI https://unimcp.online/favicon.ico` → 200: AI apps show the connector's icon from Google's favicon service for the registrable domain, `unimcp.online`.
5. **Check the redirect,** here and after every Infra apply:
   ```powershell
   curl.exe -sI https://unimcp.online/                                          # 301, location: https://giu.unimcp.online/
   curl.exe -sI https://lemon-glacier-0495f190f.4.azurestaticapps.net/          # 301 to giu.unimcp.online
   ```
   and open a PR's preview address, which must still serve that preview. If the redirect is missing, set it in the portal (`swa-unimcp-prod` → Custom domains → `giu.unimcp.online` → Set default) and find out why the apply didn't.

A new environment starts at `off`. Going back from `apex` to `subdomain` deletes nothing: incremental deployments leave the records, so remove them by hand if needed.
## Region

Production runs in **Switzerland North** (`switzerlandnorth`). [D15 "Region"](../docs/tdr/D15-azure-container-apps-hosting.md#region) explains the choice. The CMS is in Egypt, and of the two regions where this subscription could actually create a B1ms Postgres server, Switzerland North was the fastest: CMS median 80 ms, p90 99 ms. North Europe was the other, at 130 ms and 148 ms. Switzerland is in Europe but outside the EU (Swiss law, with an EU adequacy decision).

The owner's subscription is on the Visual Studio Enterprise offer, which may not create PostgreSQL Flexible Server in many regions. On 2026-12-21:

- **Plainly restricted.** Germany West Central, West Europe, Norway East, Qatar Central, East US, East US 2 and West US 2 ("Provisioning is restricted in this region"). UAE Central and Germany North listed no versions.
- **Listed but failed.** France Central and Italy North listed Standard_B1ms, but creating it failed with `SkuNotAvailable` (zones 1/2/3, and B2s too). Spain Central, Poland Central and Sweden Central failed with `RegionalAllocationFailed`.
- **Worked.** Only Switzerland North and North Europe created a server.

To check a region yourself:

```sh
az postgres flexible-server list-skus -l switzerlandnorth --only-show-errors \
  --query "{versions: [0].supportedServerVersions[].name, burstable: [0].supportedServerEditions[?name=='Burstable'][].supportedServerSkus[].name, reason: [0].reason}"
```

A restricted region returns empty lists and a `reason`. A usable one lists `18` in `versions` and `Standard_B1ms` in `burstable`.

`scripts/azure-bootstrap.sh preflight` runs the same check (`providers` and `foundation` run it too) and stops with a clear message if the region fails.

**A pass is not proof.** On this offer `list-skus` can list a SKU that creation then refuses, so the script prints a warning when the check passes. Before moving to a new region, create a throwaway server there and delete it:

```sh
az postgres flexible-server create -g <test-rg> -n <name> -l <region> --tier Burstable --sku-name Standard_B1ms --version 18 --public-access None --zone 1 --yes
```

**Pin the zone.** In Switzerland North, this subscription is refused B1ms (`SkuNotAvailable`) whenever no zone is given, but zones 1, 2 and 3 all work ([D15 "Region"](../docs/tdr/D15-azure-container-apps-hosting.md#region)). The template therefore always sets the server's zone with `postgresAvailabilityZone` (`'1'` in `production.bicepparam`). Test with the same `--zone` the template uses.

To move to another region, set `location` in `production.bicepparam` and export the same value as `LOCATION`; the script refuses to run if they differ. Delete the old resource group first, or use a new `RESOURCE_GROUP`, since a resource group stays in its region.

## Running from Git Bash on Windows

Git Bash runs the Windows Azure CLI, and its MSYS layer rewrites arguments that look like Unix paths. The script handles this by itself when `uname -s` starts with `MINGW`, `MSYS` or `CYGWIN`:

- It sets `MSYS_NO_PATHCONV=1`. Otherwise a role assignment scope like `/subscriptions/...` becomes `C:/Program Files/Git/subscriptions/...`.
- It passes the parameter file and its temporary secret files to `az` as Windows paths (`cygpath -m`), since az can't read `/c/...` or `/tmp/...` once conversion is off.

Running `az` by hand in the same shell works the same way:

```sh
export MSYS_NO_PATHCONV=1
export TMPDIR="$(cygpath -m "$TEMP")"
PARAM_FILE='C:/path/to/mcp-giu/infra/production.bicepparam'   # Windows-style, forward slashes
```

The repository's `.gitattributes` keeps `*.sh` files with LF line endings, so the script runs even when Git converts other files to CRLF.

## Backups

Postgres keeps its automatic backups for 7 days (`modules/postgres.bicep`), and Azure Backup takes a daily snapshot of the file share, kept 7 days (`modules/backup.bicep`). What is kept, the restore commands and the last restore test are in [operations: Backups](../docs/engineering/operations.md#backups) ([T065](../docs/tasks/T065-daily-backups.md)).

- **First deployment by the owner.** Protecting the share makes Azure Backup put a lock on the storage account, which the deploy identity (Contributor) may not create. The owner deployed `modules/backup.bicep` the first time, on 2026-12-21, with `az deployment group create -g rg-unimcp-prod --parameters infra/production.bicepparam` (with `IMAGE_TAG` and `ALERT_EMAIL` set). A second deployment by the owner succeeded and kept the single protected item; later runs of `infra.yml` are expected to work as Contributor, since the lock and the registration already exist.
- **The lock.** Azure Backup created the CanNotDelete lock `AzureBackupProtectionLock` on `stunimcpprod<suffix>`. Leave it. It blocks deleting the storage account, and so the resource group, until it is removed: stop the share's protection first (`az backup protection disable`), then `az lock delete -g rg-unimcp-prod -n AzureBackupProtectionLock --resource stunimcpprod<suffix> --resource-type Microsoft.Storage/storageAccounts`.
- **Firewall.** Snapshot backups and restores go through the storage firewall as a trusted Azure service, so `networkAcls.bypass` is `AzureServices`. No IP or other network is allowed.
- **No role assignment.** Azure Backup added no role assignment on the storage account in this setup; backup and restore work without one.
- **What-if noise.** Azure Backup stores the protected share under a hashed item name, so every what-if shows `protectedItems/AzureFileShare;files` as a Create, and the vault, policy and container as Modify. Deploying updates the same item; it doesn't add a second one.
- **Cost.** 5.50 USD a month protected-instance fee, plus changed data at the share's rate ([D15](../docs/tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)).

## Naming

Azure resource names use the generic short prefix **`unimcp`** (`rg-unimcp-prod`, `unimcp-web`, `kv-unimcp-prod-<suffix>`, database `unimcp` and so on), because most of them can't be renamed without recreating the resource. Public branding stays **GIU MCP**: the repository, the image `ghcr.io/pierreofficial/mcp-giu`, workflow names and everything students see. Only university-specific settings name GIU, such as the CMS and portal URLs and the tag `tenant=giu`. See [D15 "Naming"](../docs/tdr/D15-azure-container-apps-hosting.md#naming).

## Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `foundation` fails in `alerts` with `'where' operator: Failed to resolve table or column expression named 'ContainerAppConsoleLogs_CL'` | A new Log Analytics workspace has no `ContainerAppConsoleLogs_CL` table until the apps write their first log line, and Azure validates the alert query against the workspace | Fixed in `modules/alerts.bicep` with `skipQueryValidation: true`. The alert starts matching once the apps log |
| `foundation` fails in `postgres` with `ParameterOutOfRange: The value of the 'Version' should be in: []` | The subscription may not create Postgres Flexible Server in that region (`OfferRestricted`) | Run `scripts/azure-bootstrap.sh preflight`, then pick a region that passes ([Region](#region)) |
| `foundation` fails in `postgres` with `SkuNotAvailable` or `RegionalAllocationFailed`, although `preflight` passed | `list-skus` listed the SKU, but the offer or the region's capacity doesn't allow creating it | Pick a region where a test server could actually be created ([Region](#region)) |
| `foundation` fails in `postgres` with `SkuNotAvailable` in Switzerland North | On this subscription, B1ms is refused there unless the request names an availability zone | Fixed: `postgresAvailabilityZone` pins zone 1. If zone 1 is refused too, try `'2'` or `'3'` in `production.bicepparam`, only before the server exists. Rerun `foundation`; it reuses the stored Postgres password |
| `foundation` keeps failing in `postgres` with `SkuNotAvailable` for one server name, while the same request under another name works | On this offer `SkuNotAvailable` can be specific to a server name. On 2026-12-21 Azure refused B1ms for `psql-unimcp-prod-kdjza` and `-kdjza-r2` 7 times out of 7, through `foundation` and with the postgres module alone, while `-r3`, `-r4`, `-r5` and random names succeeded with the same parameters, password and zone | Only while no server of this template exists: bump `postgresServerNameRevision` in `production.bicepparam` (`r3`, then `r4`, and so on) and rerun `foundation`. Other names don't change, and the script and the `database-url` secret take the server's name and address from Azure, so nothing else needs editing. To test a name first, deploy the module alone: `az deployment group create -g rg-unimcp-prod --template-file infra/modules/postgres.bicep --parameters location=switzerlandnorth serverName=<name> databaseName=unimcp administratorLogin=unimcp availabilityZone=1 delegatedSubnetId=<snet-postgres ID> privateDnsZoneId=<private DNS zone ID> tags={} administratorLoginPassword=<the Key Vault postgres-admin-password>`, then delete the server if it isn't the one you keep. If the template's server already exists, a new revision creates a second, empty one: don't bump it then. `foundation` only treats the exact name from `postgres-name.bicep` as existing; other servers in the group are logged and ignored |
| Deploy or Infra workflow fails at `azure/login` with `AADSTS700213` (no matching federated identity record) | GitHub's OIDC token for this repository carries the immutable-ID subject `repo:pierreofficial@120118004/mcp-giu@1503193751:environment:production`, not `repo:pierreofficial/mcp-giu:environment:production`, and Azure matches the subject exactly | Run `scripts/azure-bootstrap.sh identity` again: it adds `github-production-ids` with the ID-based subject next to `github-production`, looking the IDs up from GitHub's API. The subject in the error message is the one to trust |
| Under Git Bash, `role assignment create` fails with a scope like `C:/Program Files/Git/subscriptions/...` | MSYS path conversion rewrote the scope | Use the current script, which turns conversion off; when running `az` by hand, `export MSYS_NO_PATHCONV=1` ([Git Bash](#running-from-git-bash-on-windows)) |
| `foundation` fails because a Key Vault or Log Analytics name is taken | A deleted vault keeps its name for 90 days (purge protection), a workspace for 14 days | Names carry a suffix seeded with the resource group and location, so a new region or resource group gets new names. Don't reuse a deleted resource group's name in the same region within that time |

## Assumptions to check on the first deployment

- A Postgres update without `administratorLoginPassword` keeps the current password (`foundation`, `apps` and `infra.yml` don't send it).
- The storage firewall lets only the ACA subnet (and trusted Azure services, for Azure Backup) in. To upload to the share from your machine (the archive import), add your IP for the upload, then remove it: `az storage account network-rule add -g rg-unimcp-prod --account-name <storage> --ip-address <your-ip>`.
- On the very first `apps` deployment, `web` and `worker` start before `migrate` has run; they restart until the tables exist, then stay up.
- The SMB `mountOptions` are set on each app's volume, where the Container Apps schema has them.
