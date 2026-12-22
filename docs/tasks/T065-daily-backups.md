---
id: T065
title: Daily backups (Postgres and file store)
status: In Review
milestone: M7
related_prds: [P08]
related_decisions: [D15, D04, D12, D13]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/245"
issue: 66
---

# T065: Daily backups (Postgres and file store)

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D15](../tdr/D15-azure-container-apps-hosting.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D13](../tdr/D13-student-archive-import.md)  
**Engineering:** [operations: backups](../engineering/operations.md#backups)  
**Depends on:** none. [T064](T064-staging-deployment.md) was dropped: it was closed as won't do (production directly, no separate staging, owner 2026-12-21), and the production infrastructure it planned is in place. There is no staging environment (owner, 2026-12-21): production on Azure (`rg-unimcp-prod`, Switzerland North, Container Apps) is the only one and already runs, so this task went ahead without waiting for T064 to be `Done`.

## What

Set up daily backups, kept for 7 days in Switzerland North, with a tested restore, for:

- the Postgres Flexible Server;
- the Azure Files share at `/data/files`.

## Why

- The plan requires daily backups.
- Vault entries in backups stay useless without the students' tokens ([operations](../engineering/operations.md#backups)).
- The file share now holds more than regenerable images:
  - originals are kept ([D12](../tdr/D12-keep-originals-render-on-demand.md));
  - student archive files exist only there and in the owner's folder ([D13](../tdr/D13-student-archive-import.md)).

## How

1. **Postgres (in Bicep, [T064](T064-staging-deployment.md)):**
   - Flexible Server automatic backups, with retention set to **7 days**. They are daily full snapshots plus transaction logs, so the server can be restored to any second in the window (point-in-time restore, PITR).
   - Locally redundant backup storage (geo-redundant backup can only be chosen when the server is created; not needed now).
   - Backup storage is free up to the provisioned 32 GiB ([D15 cost estimate](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)). Check the actual backup size after a week.
2. **File share (in Bicep):**
   - A Recovery Services vault in the resource group.
   - Azure Backup for Azure Files on the share, with a **daily snapshot policy kept 7 days**. Snapshots stay in the storage account and are billed there.
   - Turn on **soft delete for file shares** (7 days) on the storage account, so a deleted share can be recovered. Azure Backup raises it to 14 days when it protects the share, so the Bicep sets 14.
   - Confirm the backup cost in the [pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/) and record it in D15.
3. **Test a Postgres restore on production** (into a new server, so the live one is untouched):
   1. Restore the server to a point in time into a **new** server (`az postgres flexible-server restore`). PITR always creates a new server.
   2. Connect with the migration image, run `alembic current` and check it is at head.
   3. Count rows in a few tables against the source.
   4. Delete the new server.
   Write down how long the restore took.
4. **Test a file restore on production:**
   1. Restore one page image and one original from a snapshot to a scratch folder on the share (Azure portal or `az backup restore restore-azurefiles`).
   2. Compare their SHA-256 with the originals.
   3. Delete the scratch folder.
5. **Document in [operations: backups](../engineering/operations.md#backups):**
   - what is backed up, where and for how long;
   - the restore commands for both;
   - what a restore means for a deleted student's data (it comes back with the backup and must be deleted again; the privacy page's retention window covers this);
   - the restore test date and duration.
6. **Correct operations:** remove "the rendered-image volume is not backed up". The share holds originals and archive files and is now backed up. Keep the archive line consistent with that.

**Owner steps:** none beyond T064, unless the Recovery Services vault needs a role the deploy identity lacks. In that case the owner runs that part of the Bicep deployment once. Done: the owner's account made the first deployment on 2026-12-21, since Azure Backup puts a lock on the storage account ([infra: Backups](../../infra/README.md#backups)).

## Acceptance criteria

- [x] Postgres backup retention is 7 days, and a point-in-time restore to a new server was tested on production (into a new server) with migrations at head. Evidence: `backup.backupRetentionDays` 7 on `psql-unimcp-prod-kdjza-r3`. On 2026-12-21, PITR to 19:35:20 UTC into `psql-unimcp-restoretest-kdjza` took 7 min 11 s. `scripts/backup-restore-check.sh postgres psql-unimcp-restoretest-kdjza` showed `alembic current` 0016 (head) = heads and equal row counts in all 17 tables. The server was then deleted.
- [x] The file share has a daily backup policy with 7-day retention and share soft delete, and a file restore was tested with matching hashes. Evidence: vault `rsv-unimcp-prod`, policy `unimcp-files-daily` (daily 02:00 UTC, 7 days), share `files` `Protected`, share soft delete on (14 days). On 2026-12-21, item-level restore of one PDF and one ZIP original took 33 s; `scripts/backup-restore-check.sh hash` gave the same SHA-256 for the originals and the restored copies, equal to their content-addressed names. The scratch folder was then removed. No page image existed yet (rendered on demand), so only originals were restored.
- [x] Both are defined in `infra/` (Bicep), not only clicked in the portal. Evidence: `infra/modules/postgres.bicep` (7 days, LRS), `infra/modules/backup.bicep` (vault, policy, protected share), `infra/modules/storage.bicep` (soft delete, trusted services). Deployed with `az deployment group create` on 2026-12-21, twice; the second run kept the single protected item.
- [x] operations describes the backups, the restore steps and the test results. Evidence: [operations: Backups](../engineering/operations.md#backups).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | T064 (staging) is a dependency, but there is no staging environment. Wait for it? | Answered | No (owner, 2026-12-21): production on Azure is the only environment; record it here and go ahead. |
| Q2 | The share backup costs money. Azure Backup snapshot tier (in Bicep, about 5.50 USD a month), or free share snapshots taken by a GitHub Actions schedule (not in Bicep)? It also needs the storage firewall to let trusted Azure services in. | Answered | Azure Backup, about 5.50 USD a month, with `bypass: AzureServices` (owner, 2026-12-21). The owner also approved the temporary restore server (about 0.06 USD) and its deletion after the test. |