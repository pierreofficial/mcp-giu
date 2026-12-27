---
id: D15
title: Azure Container Apps and Postgres Flexible Server hosting
status: Accepted
date: 2026-12-20
deciders: pierreofficial
related_prds: [P01, P08]
supersedes: D11 (provider part)
superseded_by: null
---

# D15: Azure Container Apps and Postgres Flexible Server hosting

## Context

[D11](D11-hosting-region-and-provider.md) chose Europe as the region and left the provider open until M7. The first deployment ([T064](../tasks/T064-staging-deployment.md)) needs a decision.

What we deploy, from [`docker-compose.yml`](../../docker-compose.yml) and the [`Dockerfile`](../../Dockerfile):

- **One image** (`python:3.12-slim-trixie` plus headless LibreOffice, RapidOCR with ONNX Runtime, PyMuPDF), running as user uid `10001`. It runs as:
  - `mcp-giu web`: MCP over Streamable HTTP, OAuth and the login page on port 8000. It is the only process that talks to the CMS.
  - `mcp-giu worker`: extraction, OCR and rendering. It has no CMS credentials and refuses to start if any `GIU_*` variable is set ([D09](D09-web-owns-cms-worker-has-no-credentials.md)).
  - `mcp-giu migrate` (`migrate`), which runs once before a new version starts: `alembic upgrade head`, then the DML-only app role ([T066](../engineering/security-review-T066.md#owner-decisions-2026-12-21)).
- **Postgres** holds everything except files ([D05](D05-postgres-storage-and-search.md)). Local dev and CI use `postgres:18`.
- **A shared file store** at `/data/files` (`FILE_STORE_DIR`), mounted read-write by web and worker ([D12](D12-keep-originals-render-on-demand.md), [D13](D13-student-archive-import.md)):
  - original downloads (kept, [D12](D12-keep-originals-render-on-demand.md));
  - page and slide images;
  - files from the student archive import.
- **What the code needs from the platform:**
  - The CMS session pool and the per-user rate limiter ([T010](../tasks/T010-per-user-rate-limiter.md)) live in the memory of the web process.
  - Alert counters are also per process ([operations](../engineering/operations.md#alerts)).
  - The worker polls the `jobs` table every second. Between jobs it runs the hourly retention sweep ([T058](../tasks/T058-vault-expiry-cleanup.md)).

The owner confirmed these on 2026-12-20:

- **Provider:** Azure, in a European region per D11.
- **Subscription:** the owner's own pay-as-you-go subscription, not a corporate one.
- **Shape:** Azure Container Apps plus Azure Database for PostgreSQL Flexible Server, not a VM.
- **First domain:** the free `*.azurecontainerapps.io` HTTPS domain. A custom domain is bought before the student launch ([T068](../tasks/T068-domain-and-https.md)).
- **Global CMS cap:** 5 requests per second for the whole server ([T059](../tasks/T059-global-cms-cap.md), [D08](D08-read-only-request-allow-list.md#open-points)).
- **Security review:** done by an AI security-review agent before production ([T066](../tasks/T066-security-review.md)).
- **Order:** deploying may come before the lecture-reading performance work.

On 2026-12-21 the owner chose to deploy **production directly**, without a separate staging environment ([T064](../tasks/T064-staging-deployment.md)). Production starts on the free *.azurecontainerapps.io domain; the custom domain comes before the student launch. The checks this document gives to staging run on production before the beta launch ([T073](../tasks/T073-beta-launch.md)), with only the owner's CMS account.

## Decision

**We host mcp-giu on Azure Container Apps (ACA) in Switzerland North, with Azure Database for PostgreSQL Flexible Server, an Azure Files share for the file store and Key Vault for secrets.** Infrastructure is written in Bicep and deployed by GitHub Actions through OpenID Connect (OIDC). This replaces the provider part of D11; D11's region decision stands.

```mermaid
flowchart LR
    client["AI client"] -->|"HTTPS"| ingress["ACA ingress<br/>managed TLS"]
    subgraph env["ACA environment (VNet, Switzerland North)"]
        ingress --> web["web app<br/>1 replica"]
        worker["worker app<br/>no ingress, no GIU_*"]
        migrate["migrate job"]
    end
    web -->|"GET + 2 chat POSTs"| cms["cms.giu-uni.de"]
    web --> pg[("Postgres<br/>Flexible Server")]
    worker --> pg
    migrate --> pg
    web --> files[("Azure Files<br/>/data/files")]
    worker --> files
    kv["Key Vault"] -.secrets.-> web
    web -.logs.-> la["Log Analytics"]
```

### Region

**Switzerland North (Zürich)** (`switzerlandnorth`, owner, 2026-12-21).

This is the third choice on 2026-12-21. The owner's subscription is on the Visual Studio Enterprise (MSDN) offer, which may not create PostgreSQL Flexible Server in many regions:

- **Germany West Central (Frankfurt), the first choice.** The first deployment failed there ([T064](../tasks/T064-staging-deployment.md)). Azure answered `ParameterOutOfRange: The value of the 'Version' should be in: []`. `az postgres flexible-server list-skus` lists no versions there, with the reason "Provisioning is restricted in this region" (`OfferRestricted`). West Europe, Norway East, Qatar Central, East US, East US 2 and West US 2 are restricted the same way, and UAE Central and Germany North list no versions.
- **France Central (Paris), the second choice.** `list-skus` listed PostgreSQL 18 and Standard_B1ms, but creating a server failed with `SkuNotAvailable`. That happened in zones 1, 2 and 3, and with B2s too.
- **Real creation tests on the subscription.** The owner tried to create a B1ms server in each candidate region:
  - Italy North also lists B1ms but fails with `SkuNotAvailable`.
  - Spain Central, Poland Central and Sweden Central fail with `RegionalAllocationFailed`.
  - Only **Switzerland North** and **North Europe** created a B1ms server.

So `list-skus` is not reliable on this offer: it can list a SKU that creation then refuses.

- **Where the CMS is.** `cms.giu-uni.de` and the portal are hosted in Egypt, so every tool call pays the round trip from the Azure region to Egypt.
- **Latency between the two regions that work.** Measured from Azure Container Instances in each region, TCP connect time, 20 samples, 2026-12-21:

  | Region | CMS median | CMS p90 | Portal median |
  |---|---|---|---|
  | **Switzerland North** | **80 ms** | **99 ms** | **67 ms** |
  | North Europe | 130 ms | 148 ms | 122 ms |

- **Cost.** Container Apps prices are the same in both regions. Postgres B1ms costs 0.02189 USD an hour in Switzerland North and 0.018 in North Europe, about 3 USD a month more. The owner chose Switzerland North for the lower latency.
- **Data protection.** Switzerland is in Europe, as D11 asks, but not in the EU. The Swiss data protection act (revFADP) applies there, and the European Commission recognises Switzerland as giving adequate protection, so data can move between the EU and Switzerland without extra safeguards. The privacy page ([T070](../tasks/T070-privacy-and-risk-page.md)) should say the data is stored in Switzerland.
- **Earlier latency test.** This was from Azure to `cms.giu-uni.de`, a median TCP connect time. It gave about 101 ms for Switzerland North, about 106 ms for France Central, about 107 ms for Italy North and 334 ms for UAE North. Middle East regions were noisy, and some don't offer Postgres to this subscription.
- D11's older numbers (about 300 ms from Amsterdam, Germany and Finland) came from cloud test machines and a different measurement, so they don't compare directly.
- **`scripts/azure-bootstrap.sh preflight`** checks the region with `list-skus` before anything is created ([infra/README](../../infra/README.md#region)).
  - It catches regions that are plainly restricted, like Germany West Central.
  - It can't catch `SkuNotAvailable` or `RegionalAllocationFailed`, so it prints a warning when it passes.
  - When choosing a new region, try creating a throwaway B1ms server there first.
- **The availability zone must be pinned.** `foundation` then failed in Switzerland North with `SkuNotAvailable` as well. Throwaway `az postgres flexible-server create` runs (Burstable B1ms, 32 GiB, `--public-access None`, owner, 2026-12-21) showed why:
  - Without `--zone`, all 4 runs were refused, for PostgreSQL 18, 17 and 16.
  - With `--zone 1`, `2` or `3`, all 3 succeeded.
  - Without a zone, Standard_B2s in Switzerland North and B1ms in North Europe and UK South were accepted.

  On this subscription, a B1ms request without a zone is refused in Switzerland North, and a pinned zone works. The template therefore always sets the server's zone: `postgresAvailabilityZone`, `'1'` in `production.bicepparam`. High availability stays off. A server's zone can't be changed after creation.
- **`SkuNotAvailable` can be specific to a server name.** With zone 1 pinned, Azure refused B1ms for `psql-unimcp-prod-kdjza` and `psql-unimcp-prod-kdjza-r2` 7 times out of 7, through `foundation` and with the postgres module deployed alone with identical parameters, password and zone. `-r3`, `-r4`, `-r5` and random test names succeeded with the same request (owner, 2026-12-21). It isn't only a name refused after a failed create: `-r2` had never been tried before it was refused. The server name therefore takes an optional revision: `postgresServerNameRevision`, `'r3'` in `production.bicepparam`, gives `psql-unimcp-prod-<suffix>-r3`, which the owner created with the postgres module and the Key Vault password. Every other name stays the same. Bump the revision only when no server of the template exists, and test a create with the postgres module alone first ([infra/README.md](../../infra/README.md#troubleshooting)).

### Naming

Azure resource names use the generic short prefix **`unimcp`** (for example `rg-unimcp-prod`, `unimcp-web`, `kv-unimcp-prod-<suffix>`). Most of them can't be renamed without recreating the resource, and the product may later serve other universities. The public name stays **GIU MCP**: the GitHub repository, the GHCR image `ghcr.io/pierreofficial/mcp-giu`, workflow names and anything students see. Only genuinely university-specific settings, such as the CMS and portal URLs and the `tenant=giu` tag, name GIU.

- Names that must be globally unique, or that Azure keeps reserved after deletion, end in a short suffix. Bicep derives it from the resource group and the location. Key Vault keeps a deleted vault's name for 90 days (purge protection), and Log Analytics keeps a workspace name for 14 days. A redeploy in a new region therefore never reuses a name that is still reserved.
- The web app's name is part of its default URL (`https://unimcp-web.<unique>.switzerlandnorth.azurecontainerapps.io`), which students paste into their AI client until the custom domain exists.

### Component mapping

| Compose service | Azure | Settings |
|---|---|---|
| `app` (web) | ACA **container app** `unimcp-web`, external HTTPS ingress, target port 8000 | Command `mcp-giu web`. 0.5 vCPU and 1 GiB to start. **min 1, max 1 replica** (see [Scale](#scale-and-sizing)). Env: `DATABASE_URL`, `GIU_HMAC_KEY` (secrets); `PUBLIC_URL`, `GIU_TRUSTED_PROXIES`, `FILE_STORE_DIR` (plain). Probes as in [operations](../engineering/operations.md#health-endpoint): readiness and startup on `GET /healthz` (timeout 3 s or more), liveness TCP on 8000 |
| `worker` | ACA **container app** `unimcp-worker`, **no ingress** | Command `mcp-giu worker`. 1 vCPU and 2 GiB to start (OCR and LibreOffice). min 1, max 1 replica. Env: `DATABASE_URL` (secret) and `FILE_STORE_DIR` only. It gets **no `GIU_*` variable and no reference to the `GIU_HMAC_KEY` secret**; the worker refuses to start otherwise (D09) |
| `migrate` | ACA **job** `unimcp-migrate`, manual trigger | Same image, command `mcp-giu migrate` (the Alembic upgrade as the admin, then the DML-only role `unimcp_app`, [T066](../engineering/security-review-T066.md#owner-decisions-2026-12-21), and, when `NOTIFIER_DB_PASSWORD` is set, the notifier role `unimcp_notifier`, [T113](../tasks/T113-notifications-data-model.md)), env `DATABASE_URL` (admin), `APP_DB_PASSWORD` and (M14) `NOTIFIER_DB_PASSWORD`. The deploy workflow starts it and waits for success before it updates `web` and `worker` |
| (none) | ACA **container app** `unimcp-notifier`, **no ingress**, from M14 ([D18](D18-opt-in-notifications-key-and-background-checks.md), [T124](../tasks/T124-notifier-infrastructure.md)); created only once `deployNotifier` is on | Command `mcp-giu notifier`. 0.25 vCPU and 0.5 GiB, min 1, max 1 replica (it long-polls Telegram). Own identity `id-unimcp-notifier-prod`. Env: `DATABASE_URL` (role `unimcp_notifier`), `TELEGRAM_BOT_TOKEN`, `NOTIFIER_HMAC_KEY` (secrets); `NOTIFIER_VAULT_KEY_ID`, `AZURE_CLIENT_ID` (plain). No `GIU_*`, no `hmac-key` |
| `postgres` | **Azure Database for PostgreSQL Flexible Server**, Burstable B1ms (1 vCore, 2 GiB), 32 GiB storage, **PostgreSQL 18** | Private access (VNet integration) in its own delegated subnet, no public endpoint ([security](../engineering/security.md#infrastructure)). TLS required and verified: `DATABASE_URL` ends in `?sslmode=verify-full&sslrootcert=/etc/ssl/azure-postgres-roots.pem` (the Azure roots, bundled in the image; T066 F9). Automatic backups ([T065](../tasks/T065-daily-backups.md)). Pinned to availability zone 1 ([Region](#region)). No high availability at launch |
| `filestore` volume | **Azure Files** SMB share in a StorageV2 account (Standard, LRS), mounted at `/data/files` in `web` and `worker` | Environment storage definition with read-write access. Mount options set the owner to uid/gid `10001`. Details under [Azure Files](#azure-files-for-the-file-store) |
| `.env` secrets | **Key Vault** (Standard), read by the apps through a user-assigned managed identity | ACA secrets are Key Vault references ([Secrets](#secrets)) |
| (none) | **Log Analytics** workspace for the environment's console logs, plus the alert rule and action group from [operations](../engineering/operations.md#wiring-the-channels-at-deploy-time) | Daily cap and 30-day retention ([Logs](#logs-and-monitoring)) |

All of it lives in one resource group per environment. Production, the only environment for now, is `rg-unimcp-prod`. Another environment (a staging one, if it is added later) gets its own resource group, ACA environment, Postgres server, storage account and Key Vault, and shares nothing with production.

### Networking and outbound IP

- The ACA environment is a **workload-profiles environment** (the current default type) using only the serverless **Consumption** profile. It runs in a **custom VNet**:
  - a /27 infrastructure subnet for ACA;
  - a delegated subnet for Postgres;
  - a service endpoint for Storage.
- Why a custom VNet now: the environment type and VNet can't be changed after creation. A custom VNet is what allows a private Postgres and a NAT gateway later. It also gives a known subnet range for `GIU_TRUSTED_PROXIES`, which [security](../engineering/security.md#login-page-protection) says must be set to the ingress's subnet.
- **Outbound IP:** without a NAT gateway, Azure doesn't promise that the environment's outbound IP stays the same; it "might change over time" ([networking](https://learn.microsoft.com/en-us/azure/container-apps/networking)). The impact:
  - the CMS sees our traffic from an address that can change, so D11's "stable outbound IP" criterion is not met by default;
  - if the CMS ever blocks or throttles an IP, we can't predict or keep the address;
  - we can't give anyone a fixed IP. We don't need to today, because IT is not contacted ([operations: known risks](../engineering/operations.md#known-risks)).
- **Options for a static IP:**
  - a NAT gateway with a static public IP on the infrastructure subnet. That costs about 33 USD a month plus the IP and per-GB traffic ([cost table](#monthly-cost-estimate-approximate)). Because the environment already has a custom VNet, it can be added later without rebuilding;
  - Dedicated workload profiles don't give a static IP by themselves; they also need the NAT gateway.
- **Decision:** start without a NAT gateway. Add one if the CMS throttles or blocks us, or if a static IP becomes a requirement (owner, 2026-12-21, [T069](../tasks/T069-production-deployment.md) Q1).

### Azure Files for the file store

**ACA support.** ACA mounts Azure Files shares as volumes. Several apps, replicas and revisions can mount the same share read-write ([storage mounts](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts)), so web and worker share it as they do in compose.

**SMB, not NFS.**

- NFS shares need Premium (SSD) storage, which is provisioned from 100 GiB up.
- In ACA, NFS needs a custom VNet and can't use encryption in transit.
- SMB works on the cheaper Standard tier and is encrypted in transit.

**Authentication.** The environment's storage definition uses the storage account key. Bicep reads it at deploy time, so it never appears in the repository. Managed-identity authentication for SMB mounts is in preview; switch to it when it is generally available (open point).

**What our code does on the share, and the caveats:**

- **Ownership.**
  - An SMB mount has no Unix owners: every file shows the uid, gid and mode given in the mount options.
  - The image runs as uid `10001`, and the `chown` of `/data/files` in the Dockerfile is hidden by the mount.
  - Set `mountOptions` to `uid=10001,gid=10001,dir_mode=0750,file_mode=0640` and check on the first deployment that both apps can write.
- **Atomic writes.**
  - `FileStore` writes to a `.tmp-*` file in the target folder, calls `fsync`, then `os.replace` (`store/volume.py`). It takes no file locks.
  - This works on SMB 3 with the Linux client.
  - Caveat: SMB uses Windows sharing rules. Replacing or deleting a file that another replica holds open can fail or be delayed, where a local disk would just unlink it.
  - Originals are named by their SHA-256 and written once, so this is rare. The first deployment tests a page image being replaced while it is read ([T064](../tasks/T064-staging-deployment.md)).
- **Locks.** No code uses `flock` or byte-range locks; jobs are coordinated through Postgres. So the usual SMB locking caveats (and the `nobrl` option) don't apply. Add no file locking without re-checking this.
- **Case.** Azure Files SMB ignores case in names. Our names are made by code from lowercase hashes and numbers, so no two names differ only in case.
- **Symlinks.** SMB has no symlinks without `mfsymlinks`. `FileStore.path()` already refuses paths that leave the root.
- **Performance.**
  - Every file operation is a network round trip, a few milliseconds instead of microseconds. Throughput per file and per share is capped by the Standard tier.
  - Our load is small: one worker writes page images one job at a time, and web reads a few images per tool call. That should be fine.
  - The first deployment measures one large PDF extraction and render ([T064](../tasks/T064-staging-deployment.md)). If it is too slow, move to a Premium share or object storage ([D05 open points](D05-postgres-storage-and-search.md#open-points)).
- **Temporary work.** Temporary work that isn't shared, like LibreOffice's PPTX conversion in `TemporaryDirectory`, stays on the container's local disk. ACA gives each replica ephemeral storage that grows with its vCPU: 2 GiB for `web` at 0.5 vCPU and 4 GiB for the worker at 1 vCPU.

### Secrets

| Secret | Where | Read by |
|---|---|---|
| `DATABASE_URL` for `web` and `worker` (the DML-only role `unimcp_app`, `sslmode=verify-full`) | Key Vault secret `database-url-app` | `web`, `worker` |
| `DATABASE_URL` for `migrate` (the admin login, `sslmode=verify-full`) | Key Vault secret `database-url-admin` | `migrate` |
| `APP_DB_PASSWORD` (`unimcp_app`'s password, the one in `database-url-app`) | Key Vault secret `app-db-password` | `migrate` |
| `NOTIFIER_DB_PASSWORD` (M14: `unimcp_notifier`'s password, the one in `database-url-notifier`, [T113](../tasks/T113-notifications-data-model.md)) | Key Vault secret `notifier-db-password` | `migrate` |
| `GIU_HMAC_KEY` | Key Vault secret `hmac-key` | `web` only |
| `DATABASE_URL` for the notifier (role `unimcp_notifier`, `sslmode=verify-full`) | Key Vault secret `database-url-notifier` | notifier |
| `NOTIFIER_DB_PASSWORD` (`unimcp_notifier`'s password) | Key Vault secret `notifier-db-password` | `migrate` |
| `TELEGRAM_BOT_TOKEN` | Key Vault secret `telegram-bot-token`, stored by hand by the owner (Bicep only references it) | notifier |
| `NOTIFIER_HMAC_KEY` | Key Vault secret `notifier-hmac-key` | notifier |
| (unwrap of notifications copies) | Key Vault key `notifier-vault-key`, RSA 2048, not exportable | notifier (Key Vault Crypto User on that key only) |
| Postgres admin password | Key Vault secret `postgres-admin-password` | Nobody at runtime; used to create the server |
| Storage account key | Not stored by us; Bicep passes it to the environment's storage definition | ACA platform (the mount) |

- **Key Vault over plain ACA secrets.** ACA secrets can be references to Key Vault ([manage secrets](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets)), read through a user-assigned managed identity with the *Key Vault Secrets User* role. The deploy workflow never sees the values.
  - The vault has soft delete and **purge protection**. `GIU_HMAC_KEY` must outlive the database ([dev-setup](../engineering/dev-setup.md#environment-variables)): losing it makes every student a new user.
  - The vault also keeps versions, and its access log (`AuditEvent`) goes to Log Analytics.
  - It costs a few cents a month.
- **One identity per app, scoped to secrets** ([T066](../engineering/security-review-T066.md#owner-decisions-2026-12-21) F2). `id-unimcp-web-prod`, `id-unimcp-worker-prod` and `id-unimcp-migrate-prod` each have *Key Vault Secrets User* on the secrets in the "Read by" column only, so code in the worker can't read `hmac-key` or the admin URL even through its identity.
- The worker app's template references only `database-url-app`, so the HMAC key never reaches it.
- **Who sets the values:** the owner puts the values in Key Vault once, with `az keyvault secret set` from their own machine. They never go in the repository, the workflow or the logs.
- **Generating them:** the HMAC key comes from the command in [dev-setup](../engineering/dev-setup.md#environment-variables). The Postgres password is letters and digits only ([dev-setup](../engineering/dev-setup.md#environment-variables)).

### Image registry

**GitHub Container Registry (GHCR)**, image `ghcr.io/pierreofficial/mcp-giu`, published as a **public** package.

- The repository is public, and the image holds only code, tests with synthetic fixtures, and open-source packages. No secret is baked in.
- GHCR is free for public images, and ACA pulls them without registry credentials.
- Images are tagged with the commit SHA, and production deploys the SHA after the owner approves it ([T064](../tasks/T064-staging-deployment.md)). Nothing is tagged `latest`.
- **Size.** The image is large (LibreOffice, ONNX Runtime and OpenCV). Expect around 1 GB or more; the first deployment measures it. A large image slows replica starts and makes scale-from-zero cold starts long, which is one more reason to keep `web` at one replica.
- **ACR alternative.** Azure Container Registry Basic costs about 5 USD a month (10 GB included). It keeps pulls inside Azure and allows a private image with managed-identity pull. Switch to it if GHCR pulls are slow or rate-limited, or if the image must become private.

### Scale and sizing

- **web: min 1, max 1 replica.**
  - Min 1 avoids cold starts: a new replica pulls the large image and opens database connections, which would add tens of seconds to the first tool call after an idle period.
  - Max 1 because the CMS session pool, the per-user limiter and the global 5 req/s cap ([T059](../tasks/T059-global-cms-cap.md)) are in-process. Two replicas would double the CMS rate and the NTLM logins.
  - Scaling out first needs a shared limiter (for example in Postgres, like the login limiter).
  - During a deploy, ACA briefly runs the old and the new revision together. For those seconds the cap is up to 10 req/s, which we accept.
- **web size: 0.5 vCPU and 1 GiB** to start. Downloads stream to the share, and extraction runs in the worker.
- **worker: min 1, max 1 replica, 1 vCPU and 2 GiB.**
  - Min 1 because tool calls wait for extraction ([P04](../prd/P04-file-reading.md)) and because the hourly retention sweep must run.
  - A worker that scales to zero would save about 20 USD a month, but nothing wakes an app with no ingress: it would need a KEDA PostgreSQL scale rule on queued jobs, the sweep moved to a scheduled ACA job, and a cold start of tens of seconds on the first file read. **Decided (owner, 2026-12-21): the worker stays on** (min 1), so queued jobs start at once and the sweep keeps running in the worker. `workerMinReplicas` stays a Bicep parameter.
  - Peak memory of OCR plus a LibreOffice conversion is measured on the first deployment. The next sizes on the Consumption profile are 1.5 vCPU / 3 GiB and 2 vCPU / 4 GiB. OCR runs on one thread to fit 1 vCPU, so with 2 vCPU measure two threads ([T154](../tasks/T154-ocr-threads.md)).
- **Idle billing.** A replica that serves no request, uses under 0.01 vCPU and receives under 1,000 bytes/s is billed at the lower idle CPU rate ([billing](https://learn.microsoft.com/en-us/azure/container-apps/billing)). Memory costs the same idle or active. Our replicas are idle most of the day.

### Caches and state across deploys

What survives a new revision or a restart, and what doesn't (owner request, 2026-12-21):

- **In memory in `web`, lost on every new revision or restart:** the CMS and portal session pools and the per-user and global rate limiters. After a deploy, each student's first call logs in to the CMS again (a fresh NTLM login, about 2.3 s, [D11](D11-hosting-region-and-provider.md)). This is expected, not a bug. `web` runs in single revision mode at 1/1 replicas, so there is one pool and one set of limits; no shared cache (Redis) is added.
- **In Postgres, kept across deploys:** the per-user cache (`cache_entries`), jobs, the vault and settings. Expired rows are removed by the worker's hourly retention sweep ([T058](../tasks/T058-vault-expiry-cleanup.md)), which is why the worker stays on, and Postgres backups cover them ([T065](../tasks/T065-daily-backups.md)).
- **On the Azure Files share, kept for good:** the shared file cache, originals and page images ([D12](D12-keep-originals-render-on-demand.md)). It only grows: each lecture file adds its original plus its page images, and nothing expires it. The share quota is a parameter (`fileShareQuotaGiB`, 100 GiB), and a metric alert emails the owner when the share uses more than `fileShareAlertGiB` (50 GiB). The size check is in [operations](../engineering/operations.md#file-cache-size).
### TLS and domain

- Production starts on the app's default domain, `https://unimcp-web.<unique>.switzerlandnorth.azurecontainerapps.io`, with Azure's certificate and no setup. That URL is `PUBLIC_URL` (the OAuth issuer).
- HTTP is redirected to HTTPS (`allowInsecure: false`).
- Since 2026-12-22, before the student launch, it is on the custom domain `connect.giu.unimcp.online` ([T068](../tasks/T068-domain-and-https.md); domain `unimcp.online`, owner 2026-12-22), with ACA's **free managed certificate**, bound with SNI in staged Infra runs ([infra/README.md "Custom domain"](../../infra/README.md#custom-domain)). It is renewed automatically while the domain's DNS records keep pointing at the app ([managed certificates](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-managed-certificates)).
- No Caddy is needed.

### Logs and monitoring

- **Log Analytics.** The environment sends container console logs to a Log Analytics workspace (`ContainerAppConsoleLogs_CL`). The first 5 GB per month per billing account are free ([Azure Monitor pricing](https://azure.microsoft.com/en-us/pricing/details/monitor/)).
- **Cost limits.** A **daily ingestion cap** (0.15 GB) keeps a log loop from costing money. Retention is the default 30 days, at no extra charge.
- **Alerts.** The alert rule, KQL query and action group are the ones already specified in [operations: wiring the channels](../engineering/operations.md#wiring-the-channels-at-deploy-time). Bicep creates them with the email receiver, plus a metric alert on the file share's size ([Caches](#caches-and-state-across-deploys)). The Telegram and WhatsApp relays stay as specified there.
- **Probes and health:** see [operations: health endpoint](../engineering/operations.md#health-endpoint).

### Budget alert

- A **Cost Management budget** on the subscription, monthly, with email alerts at 50 %, 80 % and 100 % of actual cost and at 100 % of forecast cost ([budgets](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets)).
- **Amount: 60 USD a month** (owner, 2026-12-21), for the one production environment. The estimate below can go above it: the budget is a warning, not a cap.
- **A budget only warns; it doesn't stop anything.** The owner creates it, because it belongs to the subscription and uses their email.

### Postgres version

- **No version gap.** Flexible Server supports **PostgreSQL 18** as generally available (current minor 18.7 when checked). 19 is in preview in a few regions. The only listed 18 limitation is that `io_method = io_uring` can't be set, which we don't use ([supported versions](https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/concepts-supported-versions)).
- **What our migrations use:**
  - identity columns;
  - stored generated `tsvector` columns;
  - `websearch_to_tsquery`;
  - `pg_advisory_xact_lock`;
  - `hashtextextended`;
  - no extensions.
- All of these exist since PostgreSQL 12, so the server would work on 16 or 17 too. We use 18 to match dev and CI exactly.
- Switzerland North offers 18 to the owner's subscription: a B1ms server was created there on 2026-12-21. The bootstrap preflight checks `list-skus` again before each foundation deploy ([T064](../tasks/T064-staging-deployment.md)). If a region doesn't offer 18, pick another region rather than an older version; using 17 would mean adding 17 to the CI matrix first.

### Infrastructure as code and deploys

**Bicep** in `infra/`:

- `main.bicep` plus one parameter file per environment (only `production.bicepparam` for now);
- deployed with `az deployment group create`, after reviewing a `what-if` diff.

Why Bicep rather than plain `az` scripts:

- It is declarative and idempotent.
- It covers every resource above, including role assignments and the alert rule.
- It needs no state file (unlike Terraform).

Plain `az` commands are kept only for one-off operator actions (kill switch, restore).

**GitHub Actions with OIDC:**

- A user-assigned managed identity in each resource group has **federated credentials** for this repository's GitHub environment, and that GitHub environment requires the owner's approval. So there is no client secret in GitHub ([connect from Azure with OIDC](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect)).
- There are two subjects, because Azure matches the token's subject exactly and GitHub can send either form:
  - the name-based `repo:pierreofficial/mcp-giu:environment:production`;
  - the form with GitHub's immutable owner and repository IDs, `repo:pierreofficial@120118004/mcp-giu@1503193751:environment:production`. Names can be renamed or reused; the IDs can't.
- The first deploy run (2026-12-21) got the ID form and failed with `AADSTS700213` against the name-based credential alone. `scripts/azure-bootstrap.sh identity` now creates both, looking the IDs up at run time.
- Each identity gets *Contributor* on its own resource group only.

**The deploy workflow** (`.github/workflows/deploy.yml`), after CI passes on `main` and has pushed the image to GHCR, and after the owner approves it:

1. Checks the image tag exists on GHCR.
2. Runs the `migrate` job and waits for it.
3. Updates `web` and `worker` to the new image tag.
4. Checks `/healthz`. If anything fails, web's previous revision keeps serving (single revision mode) or is restored, and the run fails.

**Infra changes:** the workflow applies only app updates. Bicep changes are applied by the owner, or by the manual `infra.yml` workflow (what-if, then apply) after the owner approves the GitHub environment. Role assignments need more than Contributor, so the first deployment is run by the owner.

**Operator commands** (kill switch, archive import) run in the `web` app with `az containerapp exec`, or as a manual ACA job from the same image. They need the same environment variables as `web`, not the worker's. For the [student archive import](../engineering/operations.md#student-archive-import), the owner first copies the folder onto the file share (for example with `az storage file upload-batch` or Azure Storage Explorer).

### Monthly cost estimate (approximate)

**Basis for the numbers:**

- One environment (production, the only one) for one 30-day month, with the sizes above.
- List prices in USD, pay-as-you-go, as shown on Microsoft's pricing pages on 2026-12-20. Those pages default to a US region; Switzerland North can differ by about 10 %.
- Taxes are excluded.
- **These are estimates, not quotes.** Check them in the [Azure pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/) before creating resources.

| Item | Size and assumption | Approx. USD / month | Source |
|---|---|---|---|
| ACA `web` + `worker` | 1.5 vCPU and 3 GiB allocated around the clock (3.9 M vCPU-s, 7.8 M GiB-s). Memory 0.000003 USD/GiB-s; vCPU 0.000003 USD/s idle, 0.000024 USD/s active. Free grant per subscription per month: 180,000 vCPU-s, 360,000 GiB-s, 2 M requests. Mostly idle (5–20 % of vCPU time at the active rate) | **37–49** | [ACA pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/), [ACA billing](https://learn.microsoft.com/en-us/azure/container-apps/billing) |
| ACA `migrate` job | Seconds per deploy, active rate | < 0.10 | same |
| ACA `notifier` (from M14, once `deployNotifier` is on) | 0.25 vCPU and 0.5 GiB around the clock (0.65 M vCPU-s, 1.3 M GiB-s; the free grant is already used by `web` and `worker`): memory about 3.90, vCPU 1.95 idle; 5–20 % of vCPU time active ([D18](D18-opt-in-notifications-key-and-background-checks.md), [T124](../tasks/T124-notifier-infrastructure.md)). Up to about 20 if it were active all the time | **7–9** | same |
| Postgres Flexible Server | Burstable B1ms compute; 0.02189 USD an hour in Switzerland North | about 16 | [Flexible Server pricing](https://azure.microsoft.com/en-us/pricing/details/postgresql/flexible-server/) |
| Postgres storage | 32 GiB provisioned | about 4 | same |
| Postgres backup storage | Free up to 100 % of provisioned storage (32 GiB); 7-day retention stays under it | 0 | same |
| Azure Files | Standard, LRS, pay-as-you-go; a few GiB used at first, plus transactions | 1–3 | [Azure Files pricing](https://azure.microsoft.com/en-us/pricing/details/storage/files/) |
| Azure Files backup | Azure Backup snapshot tier for one share (vault `rsv-unimcp-prod`, [T065](../tasks/T065-daily-backups.md)): protected-instance fee 5.50 USD a month for a share under 250 GB (Azure retail prices API, Switzerland North, 2026-12-21). Snapshots are incremental and billed in the storage account at the share's rate (0.07 USD per GiB-month); originals never change, so they add next to nothing | about 5.50 | [Azure Backup pricing](https://learn.microsoft.com/en-us/azure/backup/azure-backup-pricing) |
| Key Vault | Standard, a few thousand reads | < 0.10 | Key Vault pricing |
| Log Analytics | Under the free 5 GB per billing account, with a daily cap | 0 | [Azure Monitor pricing](https://azure.microsoft.com/en-us/pricing/details/monitor/) |
| Private DNS zone (Postgres private access) | One zone | about 0.50 | Azure DNS pricing |
| Container registry | GHCR public package | 0 | (ACR Basic would add about 5: [ACR pricing](https://azure.microsoft.com/en-us/pricing/details/container-registry/)) |
| Outbound data | First 100 GB per month free; we send far less | 0 | Bandwidth pricing |
| **Total, one environment** | | **about 55–80**; **about 62–89** with the notifier | |
| Optional: NAT gateway for a static outbound IP | 0.045 USD per hour plus 0.045 USD per GB processed, plus a static public IP (about 3.65) | **+ about 37** | [NAT Gateway pricing](https://azure.microsoft.com/en-us/pricing/details/azure-nat-gateway/) |

**What the estimate means:**

- **A second environment** (a staging one, if added later) costs about the same again. The ACA free grant is per subscription, so it pays the full rate.
- **Ways to cut cost:** a worker that scales to zero (about 20 USD saved, see [Scale](#scale-and-sizing)); for a staging environment, stopping its Postgres server and setting its apps to min 0 between uses.
- **Budget gap:** D11's target was 5–20 USD a month at launch. That fitted a small VM. Container Apps plus a managed Postgres server costs more, and that is the price of the managed shape the owner chose. **Decided (owner, 2026-12-21):** one environment (production), worker always on, about 55–80 USD a month, budget alert 60 USD.
- **The notifier** ([T124](../tasks/T124-notifier-infrastructure.md)) adds about 7–9 USD a month once it runs, so the total is about 62–89 USD, more often above the 60 USD budget. Raising the budget (for example to 70 USD, `scripts/azure-bootstrap.sh budget 70`) is the owner's choice; it only changes when the warning emails come.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Azure Container Apps + Postgres Flexible Server + Azure Files** | Managed TLS, deploys, revisions and probes; managed Postgres backups and point-in-time restore; Key Vault and managed identities; Log Analytics alerts already designed in [operations](../engineering/operations.md); European region; the owner's own subscription | About 55–80 USD a month per environment, above D11's target; outbound IP not static without a NAT gateway; SMB file share caveats; in-process limits pin `web` to one replica | **Chosen** by the owner |
| B: One Azure VM running `docker compose` (Caddy, Postgres in a container) | Cheapest Azure option (a B1ms/B2s VM is about 15–35 USD); the compose file works unchanged; a local disk for the file store | We patch the OS, run Postgres backups and restores ourselves, renew TLS through Caddy and watch the VM; a single VM is a single point of failure with no managed restore | Rejected: the owner chose a managed platform over a VM |
| C: Hetzner VPS with `docker compose` | Cheapest overall (a few EUR a month), EU, fast local disk | Same manual operations as B, plus no managed Postgres, secret store or log alerts in one place; outside the owner's Azure subscription | Rejected: the owner chose Azure and a managed shape |
| D: Fly.io or Railway with their managed Postgres | Simple deploys and TLS; volumes available | Volumes are attached to one machine, so web and worker can't share one file store the way ours needs without object storage; another account and billing; weaker secret-store and alerting options than Key Vault and Azure Monitor | Rejected: the owner chose Azure |
| E: Azure App Service (Web App for Containers) | Managed, Azure Files mounts | No good fit for a long-running worker with no HTTP port; a fixed plan price whether used or not | Not chosen |
| F: ACA with a dedicated workload profile | Reserved capacity, more memory per replica | A management fee plus per-node cost, far above our load | Not chosen; revisit only if Consumption sizes are too small |

## Consequences

- **Positive:**
  - No servers to patch.
  - TLS, certificates, revisions and probes are handled by ACA.
  - Postgres has automatic backups with point-in-time restore.
  - Secrets live in Key Vault with soft delete and purge protection.
  - Deploys use OIDC, so there is no long-lived Azure secret in GitHub.
  - The worker's separation from the CMS credentials (D09) is enforced by having two separate apps with different secret references.
- **Negative / trade-offs:**
  - It costs about three times D11's target per environment.
  - The outbound IP isn't guaranteed static (a NAT gateway adds about 37 USD a month).
  - The file store is a network share with the SMB caveats above.
  - `web` can't scale beyond one replica until the CMS limits are shared.
  - All of it runs in one personal subscription: if billing lapses, the service stops.
- **Follow-up work:**
  - [T059](../tasks/T059-global-cms-cap.md): the 5 req/s cap.
  - [T064](../tasks/T064-staging-deployment.md): Bicep, the deploy workflows and the production deployment.
  - [T065](../tasks/T065-daily-backups.md): backups and a tested restore.
  - [T066](../tasks/T066-security-review.md): AI security review including this infrastructure.
  - [T068](../tasks/T068-domain-and-https.md): custom domain and managed certificate.
  - [T069](../tasks/T069-production-deployment.md): mostly covered by T064 since there is no staging; what is left before the student launch.
  - [operations](../engineering/operations.md) gets the Azure specifics as they are built.
- **Revisit if:**
  - the CMS blocks our IP (add a NAT gateway);
  - the cost is not acceptable (scale-to-zero worker, or a single VM as in B);
  - the load needs more than one `web` replica;
  - the file share is too slow (Premium share or object storage).

## Evidence

Sources checked on 2026-12-20. Prices are list prices and approximate.

- **ACA pricing and free grant:**
  - [Azure Container Apps pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/);
  - [Billing in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/billing): free grant, idle-rate conditions, jobs billed at the active rate.
- **ACA networking and outbound IP:**
  - [Networking in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/networking): workload-profiles environment, NAT gateway support, "Outbound IPs might change over time";
  - [Custom virtual networks](https://learn.microsoft.com/en-us/azure/container-apps/custom-virtual-networks): /27 minimum subnet, NAT gateway gives a static egress IP.
- **Azure Files mounts:**
  - [Storage mounts](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts): SMB and NFS, shared across apps and replicas, NFS needs a custom VNet and no encryption in transit, `mountOptions`, managed-identity SMB in preview, ephemeral storage sizes;
  - [Azure Files volume tutorial](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts-azure-files).
- **Secrets, jobs and scaling:**
  - [Manage secrets](https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets) (Key Vault references);
  - [Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs);
  - [Scaling](https://learn.microsoft.com/en-us/azure/container-apps/scale-app) (custom KEDA scalers).
- **TLS:** [Custom domains and free managed certificates](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-managed-certificates).
- **Postgres:**
  - [Supported versions of PostgreSQL in Flexible Server](https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/concepts-supported-versions): 18 generally available, 19 preview;
  - [Flexible Server pricing](https://azure.microsoft.com/en-us/pricing/details/postgresql/flexible-server/): B1ms about 12.41 USD a month in the default region; backup storage free up to 100 % of provisioned storage.
- **Other pricing:**
  - [Azure Files pricing](https://azure.microsoft.com/en-us/pricing/details/storage/files/);
  - [Azure Backup pricing](https://learn.microsoft.com/en-us/azure/backup/azure-backup-pricing): Azure Files snapshots are billed in the storage account;
  - [Container Registry pricing](https://azure.microsoft.com/en-us/pricing/details/container-registry/): Basic 0.167 USD a day, 10 GB included;
  - [Azure Monitor pricing](https://azure.microsoft.com/en-us/pricing/details/monitor/): first 5 GB a month per billing account free;
  - [NAT Gateway pricing](https://azure.microsoft.com/en-us/pricing/details/azure-nat-gateway/): 0.045 USD an hour plus 0.045 USD per GB.
- **Budgets and OIDC:**
  - [Cost Management budgets](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets);
  - [GitHub Actions to Azure with OIDC](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect).
- **Our code:**
  - `store/volume.py` (temp file, `fsync`, `os.replace`, no locks);
  - `cms/rate_limiter.py` and `cms/session_pool.py` (in-process);
  - `worker/loop.py` (1-second poll, hourly sweep);
  - `worker/settings.py` (refuses `GIU_*`);
  - the Alembic migrations (no extensions; features from PostgreSQL 12 or later).

## Open points

Answered since this decision (owner, 2026-12-21, [T064](../tasks/T064-staging-deployment.md)):

| Point | Answer |
|---|---|
| Cost: accept about 55–80 USD a month, or apply the cost cuts | One environment only (production directly, no staging). Worker always on (min 1). About 55–80 USD a month accepted |
| Budget amount | 60 USD a month. The estimate can exceed it; the budget warns, it doesn't cap |
| Keep a staging environment running after production starts | No staging environment |
| NAT gateway for a static outbound IP | Not now; only if the CMS throttles or blocks us ([T069](../tasks/T069-production-deployment.md) Q1) |
| Which CMS accounts are the test accounts | The owner's own CMS account only, for now ([T064](../tasks/T064-staging-deployment.md) Q1) |
| Separate Postgres roles for migrations and the app (least privilege) | Yes (owner, 2026-12-21, [T066](../tasks/T066-security-review.md) Q2): `migrate` keeps the admin, `web` and `worker` use the DML-only `unimcp_app`, both over `verify-full` ([report](../engineering/security-review-T066.md#owner-decisions-2026-12-21)) |

Still open:

| Point | Needed before |
|---|---|
| Switch the Azure Files mount to managed-identity authentication when it is generally available | After T069 |
| Domain name ([T068](../tasks/T068-domain-and-https.md)) | T068 |

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D02](D02-hosted-remote-mcp-as-production.md), [D05](D05-postgres-storage-and-search.md), [D08](D08-read-only-request-allow-list.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md), [D11](D11-hosting-region-and-provider.md) (region; provider part superseded), [D12](D12-keep-originals-render-on-demand.md), [D13](D13-student-archive-import.md)
- Engineering: [operations](../engineering/operations.md), [security](../engineering/security.md#infrastructure), [dev-setup](../engineering/dev-setup.md#environment-variables), [architecture](../engineering/architecture.md)
- Tasks: [T059](../tasks/T059-global-cms-cap.md), [T064](../tasks/T064-staging-deployment.md), [T065](../tasks/T065-daily-backups.md), [T066](../tasks/T066-security-review.md), [T068](../tasks/T068-domain-and-https.md), [T069](../tasks/T069-production-deployment.md)
