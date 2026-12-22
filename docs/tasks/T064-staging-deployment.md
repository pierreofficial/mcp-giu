---
id: T064
title: Staging deployment on Azure Container Apps
status: Done
milestone: M7
related_prds: [P01]
related_decisions: [D02, D11, D15]
depends_on: [T051, T052, T053, T054, T056, T059, T060, T061, T063]
pr: ""
issue: 65
---

# T064: Staging deployment on Azure Container Apps

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: deployment](../engineering/operations.md#deployment), [operations: environments](../engineering/operations.md#environments), [`infra/README.md`](../../infra/README.md)  
**Depends on:** [T051](T051-streamable-http-server.md), [T052](T052-oauth-authorization-server.md), [T053](T053-login-page.md), [T054](T054-nt-hash-vault.md), [T056](T056-hosted-user-context.md), [T059](T059-global-cms-cap.md), [T060](T060-kill-switch.md), [T061](T061-structured-logging.md), [T063](T063-health-endpoint.md)

> **Closed as won't do: production directly, no separate staging (owner, 2026-12-21).** The infrastructure and deploy work this task planned shipped under production (`infra/`, `.github/workflows/infra.yml` and `deploy.yml`, [operations](../engineering/operations.md#deployment)), and its live checks (steps 11 and 12) run on production before the beta launch ([T073](T073-beta-launch.md)). The status is `Done` because the task statuses have no "won't do"; issue #65 is closed as not planned.

> **Decision (owner, 2026-12-21): production directly, no separate staging.** The first and only Azure environment is production, in resource group `rg-unimcp-prod`. The checks this task planned for staging (step 11) and the Claude web check (step 12) run on production before the beta launch ([T073](T073-beta-launch.md)), with only the owner's CMS account (Q1). The Bicep takes the environment name as a parameter, so a staging environment can still be added later with its own parameter file. The task keeps its id and title so links stay valid.

## What

Deploy the service on Azure as designed in [D15](../tdr/D15-azure-container-apps-hosting.md), in Switzerland North (moved from Germany West Central, then France Central, see [Progress](#progress)):

- the `unimcp-web` and `unimcp-worker` container apps;
- the `unimcp-migrate` job;
- Postgres Flexible Server (PostgreSQL 18);
- the Azure Files share at `/data/files`;
- Key Vault and Log Analytics.

The infrastructure is written in Bicep under `infra/`. GitHub Actions deploys each merge to `main` through OIDC, after the owner approves it in the `production` GitHub environment. The service starts on the free `*.azurecontainerapps.io` HTTPS address; the custom domain ([T068](T068-domain-and-https.md)) comes before the student launch.

## Why

M7 is done when the deployed service runs the full flow from Claude web. The first deployment also checks the D15 assumptions before students use it:

- latency to the CMS;
- file share behaviour and speed;
- worker memory;
- image size;
- cost.

## How

**Owner steps (only the owner can do these; an agent must not).** The exact commands are in [`infra/README.md`](../../infra/README.md).

1. Use the owner's pay-as-you-go subscription. Register the resource providers and create the resource group `rg-unimcp-prod` in Switzerland North (`scripts/azure-bootstrap.sh providers`, which first checks with `list-skus` that the region offers PostgreSQL 18 on Standard_B1ms to the subscription).
2. Create the subscription budget ([D15: budget alert](../tdr/D15-azure-container-apps-hosting.md#budget-alert)): 60 USD a month with the owner's email (`scripts/azure-bootstrap.sh budget 60`).
3. Run the one-time bootstrap prepared by the agent (step 7) with Owner rights. It creates:
   - the deploy identity `id-unimcp-deploy-prod` (a user-assigned managed identity), its federated credentials for `environment:production` (name-based and immutable-ID subjects), and *Contributor* on the resource group (`identity`);
   - the first full Bicep deployment, including the role assignments that Contributor can't make: Key Vault Secrets User for the apps' identity, Key Vault Secrets Officer for the owner (`foundation`, then `apps <sha>`).
4. Put the secrets in Key Vault from their own machine, never in the repository or the workflow (`foundation` and `secrets` generate and store them without printing them):
   - `database-url`, with `?sslmode=require`;
   - `hmac-key` (the value of `GIU_HMAC_KEY`), generated as in [dev-setup](../engineering/dev-setup.md#environment-variables);
   - `postgres-admin-password`.
5. In GitHub:
   - set the repository variables (IDs, not secrets) `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `ALERT_EMAIL`. Until `AZURE_CLIENT_ID` is set, the deploy workflows are skipped;
   - create the `production` environment with the owner as **required reviewer**, limited to `main`. With no staging, this approval is the gate before each deploy;
   - make the GHCR package `ghcr.io/pierreofficial/mcp-giu` public after the first push.
6. Pay the monthly bill. Use the owner's own CMS account for the end-to-end check (Q1).

**Agent steps:**

7. Write `infra/main.bicep` and `infra/production.bicepparam` for everything in [D15: component mapping](../tdr/D15-azure-container-apps-hosting.md#component-mapping):
   - the VNet with the ACA /27 subnet, the Postgres delegated subnet and the Storage service endpoint;
   - the workload-profiles ACA environment (Consumption only) linked to Log Analytics, with a 0.15 GB daily cap;
   - Postgres B1ms, version 18, 32 GiB, private access with its private DNS zone, 7-day backups;
   - the storage account and SMB share, with the firewall limited to the ACA subnet;
   - the environment storage definition, with `mountOptions` `uid=10001,gid=10001,dir_mode=0750,file_mode=0640` on the apps' volumes;
   - Key Vault with purge protection, and the apps' user-assigned identity;
   - the `web` app: min/max 1, external ingress on 8000, probes per [operations](../engineering/operations.md#health-endpoint);
   - the `worker` app: min/max 1 (parameters), no ingress, secret reference `database-url` only, no `GIU_*`;
   - the `migrate` job;
   - the alert rule and action group from [operations: wiring the channels](../engineering/operations.md#wiring-the-channels-at-deploy-time), plus an alert on the file share's size.
   Add a `scripts/azure-bootstrap.sh` (or documented `az` commands) for step 3.
8. Add a publish step: on each push to `main` after CI passes, push the image to `ghcr.io/pierreofficial/mcp-giu:<sha>` with `GITHUB_TOKEN` (`packages: write`).
9. Add `.github/workflows/deploy.yml` (environment `production`, `id-token: write`, `azure/login` with OIDC). It:
   1. starts the `migrate` job with the new tag and waits for success;
   2. updates `web` and `worker` to the tag;
   3. waits for `https://<web-url>/healthz` to return 200;
   4. on failure, leaves the previous revision serving and fails the run.
   Infra changes (Bicep) run as a separate manual workflow with a `what-if` step, or by the owner.
10. Set the plain variables:
    - `PUBLIC_URL` is the app's `azurecontainerapps.io` URL until the custom domain; it is one parameter (`publicUrl`);
    - `GIU_TRUSTED_PROXIES` is the infrastructure subnet's range;
    - `GIU_CMS_GLOBAL_RPS=5`.
11. Check on production, before the beta launch, and write the results into [D15](../tdr/D15-azure-container-apps-hosting.md) or [operations](../engineering/operations.md):
    - the server's version is PostgreSQL 18, and `alembic current` is at head;
    - both apps can write to `/data/files`, and files have uid 10001;
    - replacing a page image while it is being read works (SMB sharing caveat);
    - the time to extract and render a large PDF and a PPTX, compared with local;
    - the worker's peak memory during OCR and a LibreOffice conversion (resize if it is near 2 GiB);
    - the image size and the replica start time;
    - the latency to the CMS and the time of a fresh NTLM login from the environment (D11 measured about 300 ms and 2.3 s);
    - the outbound IP, noted once to see later whether it changes;
    - a test alert reaches the action group;
    - the first week's actual cost against the estimate.
12. Run the full flow from Claude web with the owner's account: add the connector, log in, call each tool, read a file, view a page.
13. Update [operations](../engineering/operations.md) with the real names, commands (deploy, rollback to the previous revision, kill switch through `az containerapp exec`) and results.

## Progress

Done by the agent (steps 7–10 and 13 without the results):

- `infra/main.bicep`, `infra/modules/*.bicep` and `infra/production.bicepparam`. They build and lint cleanly with `az bicep`; nothing was deployed.
- `scripts/azure-bootstrap.sh` for owner steps 1–5, including the budget with the amount as an argument (default 60).
- CI's `publish` job (push to `main` only; pull request CI is unchanged), `.github/workflows/deploy.yml` (deploy and rollback by SHA) and `.github/workflows/infra.yml` (manual what-if and apply).
- [operations](../engineering/operations.md) with the real names and commands; [`infra/README.md`](../../infra/README.md) with the owner's steps in order.

First deployment attempt (owner, 2026-12-21), `scripts/azure-bootstrap.sh foundation` in Germany West Central, failed with two errors:

- `alerts`: `'where' operator: Failed to resolve table or column expression named 'ContainerAppConsoleLogs_CL'`. A brand-new Log Analytics workspace has no such table until the apps log, and Azure validated the alert query against it.
- `postgres`: `ParameterOutOfRange: The value of the 'Version' should be in: []`. The subscription is on the Visual Studio Enterprise offer, which may not create Postgres Flexible Server in Germany West Central ("Provisioning is restricted in this region"), nor in several other regions ([D15 "Region"](../tdr/D15-azure-container-apps-hosting.md#region)).

Fixed by the agent (2026-12-21):

- The log alert is created with `skipQueryValidation: true`.
- Production moves to **France Central** (owner's decision after latency tests to the CMS in Egypt: median about 106 ms). `list-skus` listed PostgreSQL 18 and Burstable B1ms there for this subscription (superseded the same day, see below). The old Germany West Central resource group is being deleted.
- `scripts/azure-bootstrap.sh preflight` (also run by `providers` and `foundation`) checks with `az postgres flexible-server list-skus` that the region offers PostgreSQL 18 on Standard_B1ms, and stops early with a clear message if not. The script no longer needs `jq`, so it runs from Git Bash on Windows.
- The name suffix is seeded with the resource group and the location, so the new deployment doesn't collide with the soft-deleted Key Vault (90 days) or Log Analytics workspace (14 days) in Germany West Central.
- Azure names use the generic `unimcp` prefix (`rg-unimcp-prod`, `unimcp-web`, database `unimcp`, Key Vault secret `hmac-key`), because they are hard to rename; public branding stays GIU MCP ([D15 "Naming"](../tdr/D15-azure-container-apps-hosting.md#naming)).

Second attempt (owner, 2026-12-21), in France Central: `list-skus` listed PostgreSQL 18 and Standard_B1ms, but creating the server failed with `SkuNotAvailable` in zones 1, 2 and 3, and with B2s too. The owner then tried to create a B1ms server in each candidate region:

- Italy North failed the same way.
- Spain Central, Poland Central and Sweden Central failed with `RegionalAllocationFailed`.
- Only Switzerland North and North Europe created one.

Measured from Azure Container Instances in each, with 20 TCP connects:

- Switzerland North: CMS median 80 ms, p90 99 ms; portal median 67 ms.
- North Europe: CMS median 130 ms, p90 148 ms; portal median 122 ms.

Fixed by the agent (2026-12-21):

- Production moves to **Switzerland North** (owner's decision for latency; Postgres B1ms costs about 3 USD a month more than in North Europe, and Container Apps prices are the same).
- The preflight keeps the `list-skus` check, but warns that a pass is not proof on this offer.
- The script handles Git Bash on Windows by itself:
  - it turns off MSYS path conversion, so `/subscriptions/...` scopes stay intact;
  - it passes Windows paths to `az`.

Third attempt (owner, 2026-12-21), in Switzerland North: `foundation` failed in `postgres` with `SkuNotAvailable`. Throwaway creation runs isolated the cause:

- B1ms without `--zone` was refused 4 out of 4 times, for PostgreSQL 18, 17 and 16.
- With `--zone 1`, `2` or `3`, all three succeeded.
- Without a zone, B2s in Switzerland North and B1ms in North Europe and UK South worked.

Fixed by the agent (2026-12-21):

- The Postgres server's availability zone is set explicitly: `postgresAvailabilityZone`, `'1'` in `production.bicepparam`. High availability stays off.
- Rerunning `foundation` after a partial failure is safe:
  - the generated Postgres password is stored in Key Vault even when the deployment fails;
  - a rerun with no server yet reuses it, so the Key Vault secret always matches the server.
- The preflight mentions the pinned zone.

Fourth attempt (owner, 2026-12-21), with zone 1 pinned: `foundation` still failed with `SkuNotAvailable` on `psql-unimcp-prod-kdjza`. The owner's tests narrowed it to the name:

- The same module succeeded in throwaway resource groups in Switzerland North and North Europe.
- It also succeeded inside `rg-unimcp-prod`, on the real subnet and private DNS zone, when only the server name changed.
- The original name kept failing, even after the old server stopped showing as dropping.

Fixed by the agent (2026-12-21):

- The server name takes an optional revision, `postgresServerNameRevision`. Production set `'r2'`, so the server would be `psql-unimcp-prod-<suffix>-r2`.
- Every other resource name is unchanged.
- The script already takes the server's address from the foundation outputs, so nothing else changes.

Fifth attempt (owner, 2026-12-21), with `'r2'`: `psql-unimcp-prod-kdjza-r2` was refused with `SkuNotAvailable` too, on its first create. Over 7 tries, through `foundation` and with the postgres module deployed alone with identical parameters, password and zone, Azure refused `-kdjza` and `-kdjza-r2` every time, while `-r3`, `-r4`, `-r5` and random test names succeeded. So on this offer the refusal can be specific to a name, not only to a name that failed before. The owner created `psql-unimcp-prod-kdjza-r3` with the postgres module and the Key Vault password.

Fixed by the agent (2026-12-21):

- Production sets `postgresServerNameRevision = 'r3'`, so `foundation` finds the owner's server and deploys without changing its password.
- `foundation` decided that Postgres existed when any flexible server was in the resource group. It now checks the exact name the template uses: `infra/postgres-name.bicep`, which creates nothing, returns it from the same naming functions as `main.bicep` (`infra/naming.bicep`). Other servers are logged and ignored.

First Deploy workflow run (2026-12-21): `azure/login` failed with `AADSTS700213`. GitHub's OIDC token carried the immutable-ID subject `repo:pierreofficial@120118004/mcp-giu@1503193751:environment:production`, and the identity only trusted `repo:pierreofficial/mcp-giu:environment:production`. The owner added the federated credential `github-production-ids` with that subject by hand.

Fixed by the agent (2026-12-21): `scripts/azure-bootstrap.sh identity` creates both credentials, each only if missing. It looks up the owner and repository IDs from GitHub's public API, or takes `GITHUB_OWNER_ID` and `GITHUB_REPOSITORY_ID`.

Waiting for the owner:

- Owner steps 1–6 in Switzerland North, from the start, in the order of [`infra/README.md`](../../infra/README.md).
- Then steps 11 and 12 on production, and their results in D15 and operations.

## Acceptance criteria

- [ ] `infra/` deploys the whole stack from an empty resource group with no manual steps other than the owner steps above.
- [ ] A merge to `main` publishes the image, runs migrations and deploys production through OIDC after the owner's approval, with no Azure secret stored in GitHub.
- [ ] The `worker` app has no `GIU_*` variable and no access to the `hmac-key` secret; Postgres has no public endpoint.
- [ ] Both apps share `/data/files` on Azure Files; files written by the worker are readable by `web`.
- [ ] Claude web adds the connector, logs in and calls tools on the deployed service (M7 milestone check).
- [ ] The measurements in step 11 are recorded, and the subscription budget alert exists.

## Blockers

None: closed as won't do (see the note at the top). The live checks of steps 11 and 12 run on production before the beta launch ([T073](T073-beta-launch.md)).

## Decisions

Owner, 2026-12-21:

- **Production directly**, no separate staging environment (see the note at the top).
- **Worker always on:** `workerMinReplicas = 1`, max 1. A worker with no ingress that scaled to zero would need a scale rule to wake it for queued jobs and a separate job for the hourly retention sweep; keeping it on avoids both. It stays a parameter in `infra/production.bicepparam`.
- **Cost:** about 55–80 USD a month for the one environment ([D15 cost estimate](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)).
- **Budget alert: 60 USD a month.** The estimate can go above it; the budget only sends emails, it doesn't stop or cap anything.
- **No NAT gateway** (static outbound IP) for now; add one only if the CMS throttles or blocks us ([T069](T069-production-deployment.md) Q1).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which CMS accounts are the staging "test accounts"? The plan names test accounts but not whose. Suggested: the owner's own account, plus one or two volunteers who agree in writing. | Answered | The owner's own CMS account only, for now. Volunteers may be added later with written consent. (owner, 2026-12-21) |
| Q2 | Is about 55–80 USD a month for staging acceptable ([D15 cost estimate](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)), and what is the budget amount? Suggested: accept it with a budget of 80 USD, keep the worker at min 1 replica, and stop the staging Postgres server and scale the apps to zero when staging isn't in use. The alternative is a worker that scales to zero (saves about 20 USD, adds a cold start to the first file read). | Superseded | There is no staging (owner, 2026-12-21). For the production environment: worker always on, about 55–80 USD a month, budget alert 60 USD ([Decisions](#decisions)). |
| Q3 | Which provider hosts staging? | Answered | Azure Container Apps plus Postgres Flexible Server in the owner's own pay-as-you-go subscription, Germany West Central, on the free `azurecontainerapps.io` domain ([D15](../tdr/D15-azure-container-apps-hosting.md)). (owner, 2026-12-20) Region changed to France Central after the first deployment failed, then to Switzerland North when Postgres couldn't be created in France Central (owner, 2026-12-21; [Progress](#progress)). |
