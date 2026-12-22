---
id: T069
title: Production deployment on Azure
status: Blocked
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

What is left here, before the student launch:

- ~~move `web` to the custom domain~~ done in [T068](T068-domain-and-https.md) on 2026-12-22: `serverDomainStage` is `live` in `infra/production.bicepparam`, which binds the domain and sets `PUBLIC_URL`;
- the alert channels beyond email ([T062](T062-metrics-and-alerts.md), [operations](../engineering/operations.md#wiring-the-channels-at-deploy-time));
- the [launch checklist](../engineering/operations.md#launch-checklist).

## What

Deploy production on Azure in its own resource group `rg-unimcp-prod` (Switzerland North). It uses the same Bicep as staging and its own custom domain ([T068](T068-domain-and-https.md)). Production deploys when a release tag is pushed, after the owner approves.

## Why

- Production deploys by tag (plan section 5).
- Production shares nothing with staging: its own database, secrets, file share and identity ([D15](../tdr/D15-azure-container-apps-hosting.md#component-mapping)).

## How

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

- [ ] Pushing a `v*` tag deploys production after the owner's approval, through OIDC, with the image built for that commit.
- [ ] Production runs in its own resource group with its own secrets, database, file share and identity; nothing is shared with staging.
- [ ] Production serves on the custom domain over HTTPS, and Claude web completes the full flow against it.
- [ ] The launch checklist is complete.

## Blockers

None. The provider is decided ([D15](../tdr/D15-azure-container-apps-hosting.md)); the domain is tracked in [T068](T068-domain-and-https.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does production get a NAT gateway with a static outbound IP from the start (about +37 USD a month), or only if the CMS throttles or blocks us? Without it, Azure doesn't promise that the outbound IP stays the same ([D15](../tdr/D15-azure-container-apps-hosting.md#networking-and-outbound-ip)). Suggested: start without it; add it if the CMS throttles or blocks us. | Answered | Not now; add one only if the CMS throttles or blocks us. (owner, 2026-12-21) |
| Q2 | Does staging keep running after production starts? Suggested: keep it, but scale its apps to zero and stop its Postgres server between uses, which brings it to about 10 USD a month (storage and the Postgres disk). A stopped Postgres server starts again by itself after 7 days, so stopping it needs a small schedule or a reminder. | Superseded | There is no staging environment: the owner chose to deploy production directly (2026-12-21, [T064](T064-staging-deployment.md)). |