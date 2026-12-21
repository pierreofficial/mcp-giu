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

Serve the website on the project's domain: the bare domain, with `www` redirecting to it. The site then shows the server's final address, `https://mcp.<domain>/mcp`, and the server's `SITE_URL` points to the domain.

## Why

[P12](../prd/P12-public-website.md) R1 and R15, and [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) decision 2. The short address on the bare domain is what students type and share, and the privacy policy URL submitted to app directories should not change later.

## How

1. In `infra/`, add to the Azure DNS zone from [T068](T068-domain-and-https.md):
   - the bare domain: an `ALIAS` record to the Static Web App, plus the `TXT` validation record;
   - `www`: a `CNAME` to the Static Web App's default address.
2. Add both hostnames to the Static Web App as custom domains (`Microsoft.Web/staticSites/customDomains`), `www` first because it validates fast. Apex validation can take up to 72 hours ([apex domains](https://learn.microsoft.com/en-us/azure/static-web-apps/apex-domain-azure-dns)). Static Web Apps issues and renews the certificates itself.
3. Redirect `www.<domain>` to the bare domain (`301`), in `staticwebapp.config.json` or the app's default-hostname setting.
4. Change the site's `SERVER_URL` to `https://mcp.<domain>/mcp` and its own `site` URL to `https://<domain>`, so canonical links and the sitemap use the domain.
5. Set the server's `SITE_URL` ([T107](T107-server-links-to-website.md)) to `https://<domain>` in `infra/production.bicepparam`.
6. Record the hostnames, the records and the renewal condition in [operations: website](../engineering/operations.md#website).

## Acceptance criteria

- [ ] `https://<domain>/` serves the site with a valid certificate, and `https://www.<domain>/` redirects to it.
- [ ] The DNS records and custom domains are in Bicep, and a second deploy changes nothing.
- [ ] The site shows `https://mcp.<domain>/mcp` everywhere it shows the server address.
- [ ] The server's links and redirects go to `https://<domain>`.
- [ ] operations names the hostnames and records.

## Blockers

- The domain is not bought ([T068](T068-domain-and-https.md) Q1).

## Open questions

None. The domain name is T068 Q1.
