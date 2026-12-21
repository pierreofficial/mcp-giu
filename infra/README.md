# infra: Azure deployment (production)

Bicep for the stack in [D15](../docs/tdr/D15-azure-container-apps-hosting.md), built in [T064](../docs/tasks/T064-staging-deployment.md). The owner chose on 2026-12-21 to deploy production directly, with no separate staging environment.

| File | What it makes |
|---|---|
| `main.bicep` | Everything below, in one resource group. `environmentName` (`prod`) goes into every name, so another environment can be added with its own parameter file |
| `production.bicepparam` | Production: `rg-mcp-giu-prod`, Germany West Central, web 1/1 replicas, worker 1/1 (always on), file share quota 100 GiB with an alert at 50 GiB |
| `modules/network.bicep` | VNet `vnet-mcp-giu-prod` (`10.40.0.0/24`): ACA subnet `10.40.0.0/27` with the Storage service endpoint, Postgres subnet `10.40.0.32/28` (delegated), private DNS zone |
| `modules/postgres.bicep` | `psql-mcp-giu-prod-<suffix>`: B1ms, PostgreSQL 18, 32 GiB, private access only, 7-day backups, database `mcp_giu` |
| `modules/storage.bicep` | `stmcpgiuprod<suffix>`: Standard LRS, SMB share `files`, firewall open only to the ACA subnet |
| `modules/keyvault.bicep` | `kv-mcp-giu-prod-<suffix>` (RBAC, purge protection) and the apps' identity `id-mcp-giu-apps-prod` with Key Vault Secrets User |
| `modules/environment.bicep` | Log Analytics `log-mcp-giu-prod` (0.15 GB a day, 30 days) and ACA environment `cae-mcp-giu-prod` (Consumption only), with the share as storage `files` |
| `modules/apps.bicep` | `web` (external ingress on 8000, probes on `/healthz`), `worker` (no ingress, only `database-url`, no `GIU_*`) and the manual job `migrate` (`alembic upgrade head`) |
| `modules/alerts.bicep` | Action group `ag-mcp-giu-prod` (email), the log alert on `event == "alert"` and the file share size alert |

`<suffix>` is five characters derived from the resource group, so names stay the same on every deployment.

The workflows that use it:

- `.github/workflows/ci.yml` (job `publish`): on each push to `main`, after every check has passed, pushes `ghcr.io/pierreofficial/mcp-giu:<commit SHA>`.
- `.github/workflows/deploy.yml`: after that, waits for the owner's approval in the `production` environment, then runs `migrate`, updates `web`, checks `/healthz` and updates `worker`. Run it by hand with an older SHA to roll back.
- `.github/workflows/infra.yml` (manual): what-if of this folder against production, then deploys it if `apply` is ticked.

Both deploy workflows are skipped until the repository variable `AZURE_CLIENT_ID` is set (step 8 below).

## Owner setup, in order

Only the owner does these; an agent must not. Run them in [Azure Cloud Shell](https://shell.azure.com) (Bash), which has the Azure CLI, `jq` and `python3`, or on a machine with the three and `az login` as the subscription owner.

1. **Merge to `main`** and wait for CI. Its `publish` job pushes the first image. Note the commit SHA (`git rev-parse origin/main`).
2. **Make the image public:** GitHub → your profile → Packages → `mcp-giu` → Package settings → Change visibility → Public. ACA pulls it without credentials.
3. **Get the script:**

   ```sh
   git clone https://github.com/pierreofficial/mcp-giu.git && cd mcp-giu
   export ALERT_EMAIL=you@example.com   # gets the service alerts and the budget emails
   ```

4. **Resource providers and resource group** (`rg-mcp-giu-prod`, Germany West Central):

   ```sh
   scripts/azure-bootstrap.sh providers
   ```

5. **Deploy identity:** `id-mcp-giu-deploy-prod`, federated credential for `repo:pierreofficial/mcp-giu:environment:production`, Contributor on the resource group:

   ```sh
   scripts/azure-bootstrap.sh identity
   ```

6. **Foundation and secrets:** network, Postgres, storage, Key Vault, Log Analytics, environment and alerts, with the role assignments Contributor can't make. Then the Key Vault secrets `postgres-admin-password`, `giu-hmac-key` and `database-url` (with `?sslmode=require`). The values are generated on your machine, go straight to Key Vault, and are never printed:

   ```sh
   scripts/azure-bootstrap.sh foundation
   scripts/azure-bootstrap.sh secrets
   ```

7. **Apps:** `web`, `worker` and `migrate` at the SHA from step 1, then the migrations. It prints the address; open `https://<address>/healthz` and expect `{"status": "ok"}`.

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

Then the checks in T064 step 11 and the Claude web check in step 12, with the owner's own CMS account only.

## Assumptions to check on the first deployment

- A Postgres update without `administratorLoginPassword` keeps the current password (`foundation`, `apps` and `infra.yml` don't send it).
- The storage firewall lets only the ACA subnet in. To upload to the share from your machine (the archive import), add your IP for the upload, then remove it: `az storage account network-rule add -g rg-mcp-giu-prod --account-name <storage> --ip-address <your-ip>`.
- On the very first `apps` deployment, `web` and `worker` start before `migrate` has run; they restart until the tables exist, then stay up.
- The SMB `mountOptions` are set on each app's volume, where the Container Apps schema has them.
