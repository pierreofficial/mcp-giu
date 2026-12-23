---
id: T069
title: Production deployment on Azure
status: In Review
milestone: M8
related_prds: [P01]
related_decisions: [D02, D11, D15]
depends_on: [T065, T062, T066, T068]
pr: ""
issue: 70
---

# T069: Production deployment on Azure

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: deployment](../engineering/operations.md#deployment), [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T065](T065-daily-backups.md), [T062](T062-metrics-and-alerts.md), [T066](T066-security-review.md), [T068](T068-domain-and-https.md). [T064](T064-staging-deployment.md) was dropped: it was closed as won't do (production directly, no separate staging, owner 2026-12-21), and the production infrastructure it planned is in place.

## Note: mostly covered by T064

On 2026-12-21 the owner chose to deploy production directly, without a separate staging environment ([T064](T064-staging-deployment.md)). T064 now builds what this task planned: `rg-unimcp-prod`, `infra/production.bicepparam`, the deploy identity federated with `environment:production`, the `production` GitHub environment with the owner as required reviewer, and `.github/workflows/deploy.yml`, which deploys the commit SHA after each merge once the owner approves (not by release tag). The original plan is kept below for reference; the steps marked **covered** are done in T064.

What was left here, before the student launch:

- ~~move `web` to the custom domain~~ done in [T068](T068-domain-and-https.md) on 2026-12-22: `serverDomainStage` is `live` in `infra/production.bicepparam`, which binds the domain and sets `PUBLIC_URL`;
- the alert channels beyond email ([T062](T062-metrics-and-alerts.md), [operations](../engineering/operations.md#wiring-the-channels-at-deploy-time)): the free one, an Azure mobile app push, is added here (`alertPush`); Telegram is [T128](T128-ops-alerts-to-telegram.md); SMS, phone and WhatsApp cost money or need the owner's accounts, so they wait for the owner;
- the [launch checklist](../engineering/operations.md#launch-checklist): checked on 2026-12-23, see the [launch record](#launch-record-2026-12-23).

## What

Production runs on Azure in its own resource group `rg-unimcp-prod` (Switzerland North), the only environment, on its own domain ([T068](T068-domain-and-https.md)). Each merge to `main` is deployed by commit SHA after the owner approves. The original plan (a `v*` release tag and a separate staging environment) is kept below for reference.

## Why

- Production must be deployed and checked before students connect (plan section 5). The plan's tag-based deploy was replaced by a SHA deploy with the owner's approval, so every merge can ship the same day.
- Production shares nothing with other environments: its own database, secrets, file share and identities ([D15](../tdr/D15-azure-container-apps-hosting.md#component-mapping)). There is no staging (owner, 2026-12-21).

## How

The original plan, kept for reference. The steps marked **covered** were done in [T064](T064-staging-deployment.md).
**Owner steps:**

1. **Covered by T064.** Create `rg-unimcp-prod` in Switzerland North and run the bootstrap from [T064](T064-staging-deployment.md) for production:
   - a deploy identity with a federated credential for `repo:pierreofficial/mcp-giu:environment:production`;
   - *Contributor* on this resource group only;
   - the first Bicep deployment with `infra/prod.bicepparam`.
2. **Covered by T064** (there is no staging to share with). Put **new** production secrets in the production Key Vault. Never reuse staging's: `database-url`, `hmac-key` (keep it for the life of the database) and `postgres-admin-password`.
3. **Covered by T064** (without the tag limit). In GitHub, create the `production` environment with the owner as **required reviewer**, limited to `v*` tags. Set `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` for it.
4. **Covered by T064:** the budget is 60 USD a month for the one environment. Raise the subscription budget to cover staging plus production ([D15 cost estimate](../tdr/D15-azure-container-apps-hosting.md#monthly-cost-estimate-approximate)).
5. Approve each production deployment in GitHub.

**Agent steps:**

6. **Covered by T064** as `infra/production.bicepparam`, except the custom domain. Add `infra/prod.bicepparam`:
   - the same sizes as staging unless staging measurements say otherwise;
   - the custom domain (`dnsZoneName`, `serverHostLabel`, `serverDomainStage`, [T068](T068-domain-and-https.md));
   - the backup settings from [T065](T065-daily-backups.md);
   - the alert channels from [T062](T062-metrics-and-alerts.md) and [operations](../engineering/operations.md#wiring-the-channels-at-deploy-time).
   Apply the decisions on Q1 and Q2.
7. **Covered by T064** as `.github/workflows/deploy.yml` (by commit SHA, not tag). Add `.github/workflows/deploy-production.yml`. It is triggered by a `v*` tag, uses environment `production` and OIDC, and:
   1. re-tags the image already built for that commit (`ghcr.io/pierreofficial/mcp-giu:<sha>` → `:<tag>`), so production runs the exact image tested on staging;
   2. runs the `migrate` job;
   3. updates `web` and `worker`;
   4. checks `https://connect.giu.unimcp.online/healthz`.
8. **Covered by T064** ([operations](../engineering/operations.md#commands)). Document rollback: re-activate the previous revision, or deploy the previous tag. A migration is not rolled back automatically, so migrations stay backward compatible for one release.
9. Follow the [launch checklist](../engineering/operations.md#launch-checklist):
   - kill switch tested on production;
   - alerts reach every channel;
   - backups running;
   - security review ([T066](T066-security-review.md)) findings closed.
10. **Covered by T064.** Update [operations](../engineering/operations.md) with the production names and commands.

## Acceptance criteria

Rewritten on 2026-12-23 to match how production is run: deploy by commit SHA with the owner's approval instead of a `v*` tag, and no staging. Checked only where verified on production.

- [x] Each merge to `main` deploys production by commit SHA after the owner approves the `production` environment, through OIDC, with the image CI built and tested for that commit (`deploy.yml`). Verified: run [51201650372](https://github.com/pierreofficial/mcp-giu/actions/runs/51201650372) deployed `c852b52`; `web`, `worker` and `notifier` run `ghcr.io/pierreofficial/mcp-giu:c852b5235f0afaf464e962d5601c8122083001dc`.
- [x] Production runs in its own resource group with its own secrets, database, file share and identities. Verified: each app has only its own identity, and the shared `id-unimcp-apps-prod` was deleted on 2026-12-23 ([T066](T066-security-review.md)).
- [x] Production serves on its custom domain over HTTPS only. Verified: `https://connect.giu.unimcp.online/healthz` answers 200 with HSTS, `http://` redirects to `https://`, the managed certificate is valid until 2027-06-22, and the OAuth issuer is `https://connect.giu.unimcp.online/`.
- [ ] Claude web completes the full flow against `https://connect.giu.unimcp.online/mcp`. Not verified by the agent (needs a student account); the owner's [T072](T072-client-compatibility-check.md) check ran before the domain move.
- [ ] The [launch checklist](../engineering/operations.md#launch-checklist) is complete. Seven of ten items done on 2026-12-23; left: the kill switch and alert channel test, the client flow on the new address, and the beta group ([launch record](#launch-record-2026-12-23)).

## Launch record 2026-12-23

Checked against production between 01:00 and 01:30 UTC with read-only `az`, `curl` and `gh` commands.

| Item | State | Evidence | Owner action |
|---|---|---|---|
| Security review ([T066](T066-security-review.md)) | Done | Every finding fixed or accepted. The cleanup ran on 2026-12-23 at 01:08 UTC: `id-unimcp-apps-prod` and its vault-wide role are gone, `database-url` is soft-deleted (recoverable until 2027-03-23), no vault-scope role assignment is left. | Optional, from the report: `can_admins_bypass` on the `production` environment is still `true`. |
| History scan, synthetic fixtures | Done | [T066 report](../engineering/security-review-T066.md#verified-as-expected). | None. |
| Repository public | Done | `gh repo view`: `PUBLIC` ([T067](T067-make-repo-public.md)). | None. |
| Domain and HTTPS | Done | `/healthz` 200 with `strict-transport-security: max-age=31536000`; `http://` answers 301; certificate CN `connect.giu.unimcp.online`, valid 2026-12-22 to 2027-06-22; `POST /mcp` without a token answers 401 with `resource_metadata` on the new address. | None. |
| Production deployed | Done | `unimcp-web`, `unimcp-worker` and `unimcp-notifier` Running at image `c852b52`, one replica each; the last three `unimcp-migrate` runs succeeded; CI on `main` (`4c47e3e`) passed. | Approve or reject the waiting Deploy run [51203289295](https://github.com/pierreofficial/mcp-giu/actions/runs/51203289295) (`4c47e3e`, T134). |
| Backups running, restore tested ([T065](T065-daily-backups.md)) | Done | Postgres: 7-day retention, daily full backups on 2026-12-21 and 2026-12-22 at 12:17 UTC, earliest restore point 2026-12-21 12:16 UTC. Files: `rsv-unimcp-prod` item `files` Protected and Healthy, last backup 2026-12-22 02:02 UTC, two recovery points, delete lock on. Restores tested on 2026-12-21 (T065). | None. |
| Alerts fire | Done | Action group `ag-unimcp-prod` enabled; `alert-unimcp-prod-alert-line`, the four notifier rules and the file share size alert enabled and pointing at it. The alert-line rule fired 8 times on 2026-12-22 (`notify_poll_conflict` right after each deploy, [operations](../engineering/operations.md#alerts)), so the path to the action group works. | Confirm those 8 emails reached the inbox. |
| Every alert channel | Not done | Only the email receiver exists. This PR adds a free Azure mobile app push receiver (`alertPush`). Telegram is [T128](T128-ops-alerts-to-telegram.md) (blocked on the owner's answers); SMS, phone and WhatsApp cost money or need the owner's accounts. | Run Infra (what-if, then apply) after the merge; install the Azure app and sign in with the alert address. Answer T128. Decide on SMS, phone and WhatsApp. |
| Kill switch tested on production | Not done | Documented in [operations: kill switch](../engineering/operations.md#flipping-it); no `kill_switch_*` or `cms_request_paused` line in 30 days of logs, so it was never flipped on production. | Test with the owner's account (below). |
| Budget | Done | Budget `unimcp`: 70 USD a month, 28.58 USD spent on 2026-12-23; emails at 50, 80 and 100 % spent and 100 % forecast. It emails the owner directly, not through the action group. | Optional: add `ag-unimcp-prod` to the budget's action groups so budget alerts also push. |
| Website, privacy, terms, support contact | Done | `https://giu.unimcp.online/`, `/privacy/`, `/terms/` and `/get-started/` answer 200; the support e-mail link is on every page. `https://unimcp.online/` answers 200 with a valid certificate since the apex stage was applied (2026-12-23, [T108](T108-website-custom-domain.md)); it serves the site until the redirect is set. | The owner sets `giu.unimcp.online` as the default domain (portal, [T108](T108-website-custom-domain.md) step 5); then check that `https://unimcp.online/` redirects to `https://giu.unimcp.online/`. |
| Get-started guides | Done | `/get-started/` and the per-app guides answer 200 ([T071](T071-student-guide.md)). | None. |
| Client check | Not done | [T072](T072-client-compatibility-check.md) is done, but before the move to `connect.giu.unimcp.online`. | Add the connector `https://connect.giu.unimcp.online/mcp` in Claude (web or mobile), sign in, and run one CMS tool. |
| Beta group | Not done | Owner decision. | Choose and onboard the beta group. |

**Kill switch and alert test** (owner, about 15 minutes, [operations](../engineering/operations.md#wiring-the-channels-at-deploy-time) step 4):

1. `az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch on"`
2. In Claude, call any CMS tool with the owner's account. Expect a "paused" answer, then a `kill_switch_on` alert by email (and push, after the Infra run) within 5 to 10 minutes.
3. `az containerapp exec -n unimcp-web -g rg-unimcp-prod --command "mcp-giu kill-switch off"`, then `... "mcp-giu kill-switch status"`, then call the tool again: it answers normally.

## Blockers

None. The provider is decided ([D15](../tdr/D15-azure-container-apps-hosting.md)); the domain is tracked in [T068](T068-domain-and-https.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does production get a NAT gateway with a static outbound IP from the start (about +37 USD a month), or only if the CMS throttles or blocks us? Without it, Azure doesn't promise that the outbound IP stays the same ([D15](../tdr/D15-azure-container-apps-hosting.md#networking-and-outbound-ip)). Suggested: start without it; add it if the CMS throttles or blocks us. | Answered | Not now; add one only if the CMS throttles or blocks us. (owner, 2026-12-21) |
| Q2 | Does staging keep running after production starts? Suggested: keep it, but scale its apps to zero and stop its Postgres server between uses, which brings it to about 10 USD a month (storage and the Postgres disk). A stopped Postgres server starts again by itself after 7 days, so stopping it needs a small schedule or a reminder. | Superseded | There is no staging environment: the owner chose to deploy production directly (2026-12-21, [T064](T064-staging-deployment.md)). |