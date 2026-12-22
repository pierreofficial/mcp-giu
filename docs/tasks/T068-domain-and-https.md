---
id: T068
title: Domain and HTTPS
status: Blocked
milestone: M8
related_prds: [P07]
related_decisions: [D11, D15, D17]
depends_on: []
pr: ""
issue: 69
---

# T068: Domain and HTTPS

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)  
**Engineering:** [operations: hosting](../engineering/operations.md#hosting)  
**Depends on:** none. [T064](T064-staging-deployment.md) was dropped: it was closed as won't do (production directly, no separate staging, owner 2026-12-21), and the production infrastructure it planned is in place.

## What

Buy the production domain and make the infrastructure able to serve production on it:

- its DNS records;
- a custom hostname on Azure Container Apps;
- ACA's free managed certificate.

There is no staging environment (owner, 2026-12-21, [T064](T064-staging-deployment.md)). Production starts on its free `*.azurecontainerapps.io` address ([D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain)), used only by the owner, and moves to the custom domain before the student launch ([T069](T069-production-deployment.md)). In `infra/production.bicepparam` that is the `publicUrl` parameter plus the binding below.

## Why

- Students add the server URL as a custom connector, so it needs a stable HTTPS domain that we own.
- `PUBLIC_URL` is the OAuth issuer and the only `Host` accepted on `/mcp`. Changing it after launch breaks every student's connection, so production moves to its final domain before any student connects. Only the owner's own connection has to be added again.

## How

**Owner steps:**

1. Choose and buy the domain (Q1) from a registrar, paid by the owner.
2. Host its DNS in an Azure DNS zone in `rg-unimcp-prod`, about 0.50 USD a month, so records live in Bicep; set the registrar's name servers to the zone's. The website on the bare domain needs it: an apex `ALIAS` record to the Static Web App is an Azure DNS feature ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains), [T108](T108-website-custom-domain.md)).

**Agent steps:**

3. Serve the server on `mcp.<domain>`, not the bare domain, which belongs to the public website ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains), owner, 2026-12-21).
   - A subdomain needs only a `CNAME` to the app's address plus a `TXT` record `asuid.mcp` holding the environment's domain verification ID.
   - The bare domain would need an `A` record to the environment's IP, which is not guaranteed static.
   - The website's records on the bare domain and `www` are [T108](T108-website-custom-domain.md).
4. Add custom-domain support to `infra/`:
   - an optional `customDomain` parameter;
   - the DNS records (if Azure DNS is used);
   - the managed certificate (`Microsoft.App/managedEnvironments/managedCertificates`, CNAME validation);
   - the hostname binding on the `web` app with SNI.
   The binding is two steps (add the hostname, then bind the certificate once it is issued), so the deployment runs in that order ([managed certificates](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-managed-certificates)).
   - When the parameter is set, `PUBLIC_URL` becomes `https://mcp.<domain>`.
   - HTTP redirects to HTTPS.
   - Add HSTS on the login, consent and disconnect pages if [security](../engineering/security.md#infrastructure) still proposes it.
5. Prove the flow on production with the final hostname, before the student launch:
   1. The certificate is issued and the page loads over HTTPS with a valid certificate.
   2. `/healthz` answers.
   3. The OAuth metadata shows the custom issuer.
   4. The owner adds the connector again with the new address.
6. Document in [operations: hosting](../engineering/operations.md#hosting):
   - the domain and DNS records;
   - that managed certificates renew themselves while the `CNAME` points at the app, and break if it is removed.

## Acceptance criteria

- [ ] The domain is bought and its DNS is set up, with no personal data in public WHOIS (registrar privacy on).
- [ ] `infra/` can bind a custom domain with an ACA managed certificate and sets `PUBLIC_URL` from it.
- [ ] The flow was proven on production before the student launch: valid HTTPS certificate, `/healthz` 200, OAuth issuer on the custom domain.
- [ ] operations names the domain, the records and the renewal condition.

## Blockers

- The domain name is not chosen or bought (Q1; the owner buys it before production).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which domain name, and which registrar? Suggested: a short neutral name that doesn't suggest GIU runs the service (for example around `unimcp`). The website uses the bare domain and the server `mcp.` ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)). | Open | |
| Q2 | TLS: Caddy or the platform's certificates? | Answered | ACA's free managed certificate on the custom domain; production uses the free `azurecontainerapps.io` domain until then, with only the owner's account ([D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain)). (owner, 2026-12-20) |