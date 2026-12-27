---
id: T108
title: Website custom domain
status: Done
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T068, T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/337"
issue: 236
---

# T108: Website custom domain

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)  
**Engineering:** [operations: website](../engineering/operations.md#website), [operations: hosting](../engineering/operations.md#hosting)  
**Depends on:** [T068](T068-domain-and-https.md), [T103](T103-website-scaffold-and-deploy.md)

## What

Serve the website on the project's domain, in the layout the owner chose on 2026-12-22 ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)): the site on `giu.unimcp.online`, and the bare `unimcp.online` redirecting to it. The site then shows the server's final address, `https://connect.giu.unimcp.online/mcp` ([T068](T068-domain-and-https.md)), and the server's `SITE_URL` points to `https://giu.unimcp.online`.

## Why

[P12](../prd/P12-public-website.md) R1 and R15, and [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) decision 2. The domain `unimcp.online` is generic, one subdomain per university, so GIU's site is on `giu.`; the bare domain redirects there until it has a page of its own. The privacy policy URL submitted to app directories should not change later.

## How

The domain layout is the owner's (T068 Q1, 2026-12-22). Each stage is a pull request and an Infra run, like [T068](T068-domain-and-https.md)'s, so nothing breaks while a domain validates ([infra/README.md "Website domain"](../../infra/README.md#website-domain)).

1. **`giu` in Bicep** (`siteHostLabel = 'giu'`, `siteDomainStage = 'subdomain'`). In the zone `unimcp.online` that T068 adopted: `CNAME giu` → the Static Web App's default address, then the custom domain `giu.unimcp.online` on `swa-unimcp-prod` (`Microsoft.Web/staticSites/customDomains`, `cname-delegation`), which validates as it is added. Static Web Apps issues and renews the certificate. The host label is a parameter next to T068's `serverHostLabel`, so another university's subdomain is a parameter change.
2. **The site's own address.** Once `https://giu.unimcp.online` serves the site: the site's `SITE_URL` (`site/astro.config.mjs`, Astro's `site`, so canonical links and the sitemap use the domain) and the link check's base, and the server's `SITE_URL` ([T107](T107-server-links-to-website.md)): `siteUrl` in `infra/production.bicepparam`, which reaches `unimcp-web` and the notifier's `/help` link with the next Infra apply.
3. **The bare domain's custom domain, by hand.** ARM can't create it: with `dns-txt-token` the deployment waits for a validation that needs the token the resource returns only once created ([static-web-apps#608](https://github.com/Azure/static-web-apps/issues/608)). So it is added once with `az staticwebapp hostname set … --validation-method dns-txt-token --no-wait`, and its token copied into `siteApexValidationToken`. The token is published in DNS, so it is not a secret. Incremental deployments leave this custom domain alone.
4. **The bare domain's records in Bicep** (`siteDomainStage = 'apex'`): an Azure DNS alias `A` record at `@` pointing at the Static Web App (a bare domain can't have a `CNAME`; [apex domains](https://learn.microsoft.com/en-us/azure/static-web-apps/apex-domain-azure-dns)), and the token in `TXT @` and `TXT _dnsauth` (the docs name the first, the service also reads the second). Validation can take up to 72 hours. The Free plan allows 2 custom domains, which these two use up ([plans](https://learn.microsoft.com/en-us/azure/static-web-apps/plans)); no `www`.
5. **The redirect.** Make `giu.unimcp.online` the app's default domain (portal: Custom domains → Set default; in Bicep since [T152](T152-small-fixes.md), because an Infra run cleared the portal's setting), which redirects the other custom domains and the free address to it with a `301`. `staticwebapp.config.json` can't match on host name.
6. **The server's address on the site** (done right after T068's `live`, [#312](https://github.com/pierreofficial/mcp-giu/pull/312)): `SERVER_URL` in `site/src/config.ts` is `https://connect.giu.unimcp.online`, so `MCP_URL`, `DISCONNECT_URL` and the VS Code and Cursor install links follow.
7. Record the hostnames, the records and the renewal condition in [operations: website](../engineering/operations.md#website).

## Acceptance criteria

- [x] `https://giu.unimcp.online/` serves the site with a valid certificate (2026-12-23), and so does `https://unimcp.online/` (custom domain `Ready` 2026-12-23; `/favicon.ico` 200).
- [x] `https://unimcp.online/` redirects to `https://giu.unimcp.online/`: the owner set the default domain (step 5) on 2026-12-23. `https://unimcp.online/` and the free address `https://lemon-glacier-0495f190f.4.azurestaticapps.net/` answer `301` to `https://giu.unimcp.online/` (`/favicon.ico` to `https://giu.unimcp.online/favicon.ico`), and the PR preview addresses still serve their previews (`200`).
- [x] The DNS records and the `giu` custom domain are in Bicep, and a second deploy changes nothing: the `apex` run's what-if ([51216303216](https://github.com/pierreofficial/mcp-giu/actions/runs/51216303216)) left the zone, the `giu` and `connect.giu` records and the `giu` custom domain as they were (its `Modify` lines are what-if noise: values it can't resolve before deploying, and read-only properties) and only created `A @`, `TXT @` and `TXT _dnsauth`. The bare domain's custom domain and the default-domain setting are the documented manual steps (3 and 5).
- [x] The site shows `https://connect.giu.unimcp.online/mcp` everywhere it shows the server address ([#312](https://github.com/pierreofficial/mcp-giu/pull/312), deployed 2026-12-22).
- [x] The server's links and redirects go to `https://giu.unimcp.online` (`siteUrl` in `infra/production.bicepparam`; on 2026-12-23 `https://connect.giu.unimcp.online/` and `/privacy` answer `302` to `https://giu.unimcp.online/` and `/privacy/`).
- [x] operations names the hostnames and records.

## Blockers

None. The server is live on its domain since 2026-12-22 ([T068](T068-domain-and-https.md)); `giu.unimcp.online` is `Ready` (stage `subdomain`, [#314](https://github.com/pierreofficial/mcp-giu/pull/314)), and so is the bare domain, added by hand on 2026-12-23 (step 3) with its records in stage `apex` ([#328](https://github.com/pierreofficial/mcp-giu/pull/328), applied 2026-12-23); the owner set `giu.unimcp.online` as the default domain on 2026-12-23 (step 5).

## Open questions

None. The domain and its layout are T068 Q1 (owner, 2026-12-22).
