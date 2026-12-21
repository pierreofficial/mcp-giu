---
id: D11
title: Hosting region and provider
status: Accepted (region) / Superseded by D15 (provider)
date: 2026-12-19
related_prds: [P01, P08]
superseded_by: D15 (provider part)
---

# D11: Hosting region and provider

> **Provider part superseded (2026-12-20)** by [D15](D15-azure-container-apps-hosting.md): Azure Container Apps and Postgres Flexible Server in Switzerland North (first Germany West Central, then France Central; moved on 2026-12-21, see [D15 "Region"](D15-azure-container-apps-hosting.md#region)). The region decision below still stands.

## Context

The hosted server ([D02](D02-hosted-remote-mcp-as-production.md)) must:

- reach `cms.giu-uni.de` reliably and fast, from a cloud IP;
- log in with NTLM from that IP, repeatedly, without being throttled;
- host personal data (encrypted NT hashes, per-user caches) in a jurisdiction with clear data protection rules ([P08](../prd/P08-privacy-and-trust.md));
- run Docker (one image with LibreOffice), Postgres and automatic TLS, for roughly 5–20 USD a month at launch.

### Feasibility results (2026-12-19)

| Check | Result |
|---|---|
| Reachability from cloud IPs | Cloud IPs from **AWS, Google, Azure, Hetzner and DigitalOcean** all reach the CMS |
| Latency | **Europe is fastest**: about 300 ms from Amsterdam, Germany and Finland |
| NT-hash login from the cloud | Works |
| Throttling | 10 repeated logins from one IP were **not** throttled |
| Login cost | About **2.3 s** per fresh NTLM login |

## Decision

**Region: Europe. Accepted.** It is the fastest region to the CMS and puts the data under the GDPR.

**Provider: decided in [D15](D15-azure-container-apps-hosting.md)** (2026-12-20): Azure Container Apps with Azure Database for PostgreSQL Flexible Server, in Switzerland North. The options below are kept as the record of what was compared.

## Options considered

### Region

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Europe** (e.g. Amsterdam, Germany, Finland) | Fastest measured (~300 ms); GDPR; many providers | Data outside Egypt (to be explained in the privacy page) | **Chosen** |
| Middle East / Egypt | Close to students | Europe measured fastest to the CMS; fewer affordable managed options | Not chosen |
| US | Cheapest options | Slower to the CMS than Europe; weaker fit for GDPR-based privacy promises | Not chosen |

### Provider (decided in D15)

| Option | Pros | Cons |
|---|---|---|
| Small VPS (e.g. Hetzner) with `docker compose` | Cheapest; full control; LibreOffice and volumes are easy | More manual: OS updates, backups, TLS (Caddy), monitoring |
| Managed container platform (e.g. Fly.io, Railway, Azure Container Apps) with managed Postgres | Easier deploys, managed backups and TLS, secret store | A bit more expensive; volume and image-size limits to check for LibreOffice and page images |

Criteria for the choice: EU region, Docker image support (large image with LibreOffice), a persistent volume or object storage for page images, managed or easy Postgres backups, a secret store, automatic TLS for our own domain, a stable outbound IP, and cost within about 5–20 USD a month at launch.

## Consequences

- **Positive:** Europe gives good latency and a clear legal frame. Every tested provider reaches the CMS, so the provider choice can be made on operations and cost.
- **Negative / trade-offs:** Personal data of Egyptian students is stored abroad; the privacy page must say so ([P08](../prd/P08-privacy-and-trust.md)). All traffic comes from one IP; only 10 logins were tested, so behaviour with hundreds of students is unknown until the beta.
- **Follow-up work:** Choose the provider and domain before M7 (staging) and M8 (production). Record the provider choice in a new TDR that supersedes the provider part of this one.

## Evidence

The feasibility results table above (2026-12-19).

## Open points

| Decision | Needed before |
|---|---|
| Domain name | M8 ([T068](../tasks/T068-domain-and-https.md)) |

Resolved (2026-12-20, [D15](D15-azure-container-apps-hosting.md)):
- Hosting provider: Azure Container Apps and Postgres Flexible Server, Switzerland North. Production starts on the free `azurecontainerapps.io` domain, without a separate staging (owner, 2026-12-21); the custom domain is bought before the student launch.

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D02](D02-hosted-remote-mcp-as-production.md), [D05](D05-postgres-storage-and-search.md), [D15](D15-azure-container-apps-hosting.md) (provider)
- Engineering: [operations](../engineering/operations.md)
