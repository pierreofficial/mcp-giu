---
id: T108
title: Website custom domain
status: Blocked
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T068, T103]
pr: ""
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

1. In `infra/`, add to the Azure DNS zone `unimcp.online` that [T068](T068-domain-and-https.md) adopts (`dnsZone` in `main.bicep`):
   - `giu`: a `CNAME` to the Static Web App's default address;
   - the bare domain: an `ALIAS` record to the Static Web App, plus the `TXT` validation record.
   Keep the website's host label a parameter next to T068's `serverHostLabel`, so another university's subdomain is a parameter change.
2. Add both hostnames to the Static Web App as custom domains (`Microsoft.Web/staticSites/customDomains`), `giu` first because it validates fast (`cname-delegation`). Apex validation (`dns-txt-token`) can take up to 72 hours ([apex domains](https://learn.microsoft.com/en-us/azure/static-web-apps/apex-domain-azure-dns)). Static Web Apps issues and renews the certificates itself. The Free plan allows 2 custom domains, which these two use up ([plans](https://learn.microsoft.com/en-us/azure/static-web-apps/plans)); no `www`.
3. Redirect the bare domain to `https://giu.unimcp.online` (`301`): make `giu.unimcp.online` the Static Web App's default domain, which redirects its other custom domains to it (`staticwebapp.config.json` can't match on host name). If that redirect doesn't cover the apex, record what does.
4. Change the site's `SERVER_URL` (`site/src/config.ts`) to `https://connect.giu.unimcp.online`, so `MCP_URL`, `DISCONNECT_URL` and the VS Code and Cursor install links follow. This goes out right after T068's `live` stage: from then on `/mcp` accepts only the new host, so the old address on the site stops working. Change the site's own `SITE_URL` (`site/astro.config.mjs`, Astro's `site`) to `https://giu.unimcp.online`, so canonical links and the sitemap use the domain.
5. Set the server's `SITE_URL` ([T107](T107-server-links-to-website.md)) to `https://giu.unimcp.online`: the `siteUrl` parameter in `infra/production.bicepparam`, which goes to `unimcp-web` and to the notifier's `/help` link. Only after `https://giu.unimcp.online` serves the site.
6. Record the hostnames, the records and the renewal condition in [operations: website](../engineering/operations.md#website).

## Acceptance criteria

- [ ] `https://giu.unimcp.online/` serves the site with a valid certificate, and `https://unimcp.online/` redirects to it.
- [ ] The DNS records and custom domains are in Bicep, and a second deploy changes nothing.
- [ ] The site shows `https://connect.giu.unimcp.online/mcp` everywhere it shows the server address.
- [ ] The server's links and redirects go to `https://giu.unimcp.online`.
- [ ] operations names the hostnames and records.

## Blockers

- The server's hostname must be live first ([T068](T068-domain-and-https.md) `serverDomainStage = 'live'`), for step 4's `SERVER_URL`.

## Open questions

None. The domain and its layout are T068 Q1 (owner, 2026-12-22).
