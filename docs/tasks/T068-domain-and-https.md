---
id: T068
title: Domain and HTTPS
status: Done
milestone: M8
related_prds: [P07]
related_decisions: [D11, D15, D17]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/308"
issue: 69
---

# T068: Domain and HTTPS

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)  
**Engineering:** [operations: hosting](../engineering/operations.md#hosting)  
**Depends on:** none. [T064](T064-staging-deployment.md) was dropped: it was closed as won't do (production directly, no separate staging, owner 2026-12-21), and the production infrastructure it planned is in place.

## What

Give production its domain and make the infrastructure serve the MCP server on it:

- the domain `unimcp.online` and its Azure DNS zone;
- the server's DNS records;
- a custom hostname on Azure Container Apps, `connect.giu.unimcp.online`;
- ACA's free managed certificate.

There is no staging environment (owner, 2026-12-21, [T064](T064-staging-deployment.md)). Production starts on its free `*.azurecontainerapps.io` address ([D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain)), used only by the owner, and moves to the custom domain before the student launch ([T069](T069-production-deployment.md)). The website's hostnames are [T108](T108-website-custom-domain.md).

## Why

- Students add the server URL as a custom connector, so it needs a stable HTTPS domain that we own.
- `PUBLIC_URL` is the OAuth issuer and the only `Host` accepted on `/mcp`. Changing it after launch breaks every student's connection, so production moves to its final domain before any student connects. Only the owner's own connection has to be added again.

## How

**Domain layout** (owner, 2026-12-22, replacing "website on the bare domain, server on `mcp.<domain>`" of 2026-12-21; [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)): `unimcp.online` is generic, so it can later serve several universities, one subdomain each. For GIU:

| Host | Serves | Task |
|---|---|---|
| `connect.giu.unimcp.online` | The MCP server: connector URL `https://connect.giu.unimcp.online/mcp`, `PUBLIC_URL` `https://connect.giu.unimcp.online` | This task |
| `giu.unimcp.online` | The website | [T108](T108-website-custom-domain.md) |
| `unimcp.online` | Redirects to `https://giu.unimcp.online` for now | [T108](T108-website-custom-domain.md) |

The server's label is `connect.giu`, not `mcp.giu` (owner, 2026-12-22): it doesn't repeat "mcp", and "connect" says what it is to students who aren't technical. Azure resource names keep the `unimcp` prefix; the user-visible name stays "GIU MCP".

**Owner steps (done):**

1. Bought `unimcp.online` on Spaceship on 2026-12-22, with WHOIS privacy on (Q1).
2. Hosted its DNS in Azure DNS (owner's choice), so records live in Bicep: the zone `unimcp.online` in `rg-unimcp-prod` (tag `app=unimcp`, name servers `ns1-08.azure-dns.com`, `ns2-08.azure-dns.net`, `ns3-08.azure-dns.org`, `ns4-08.azure-dns.info`), created by hand on 2026-12-22, and Spaceship's name servers set to these.

**Agent steps:**

3. Serve the server on a subdomain, not the bare domain:
   - a subdomain needs only a `CNAME` to the app's address plus a `TXT` record `asuid.<label>` holding the environment's custom domain verification ID;
   - the bare domain would need an `A` record to the environment's IP, which is not guaranteed static.
4. Add custom-domain support to `infra/` ([infra/README.md "Custom domain"](../../infra/README.md#custom-domain)):
   - `dnsZoneName` (`unimcp.online`): the zone, adopted as it is (same name, location `global` and tags), so a what-if shows no change to it;
   - `serverHostLabel` (`connect.giu`): the one place the server's host is named; the records, the certificate, the binding and `PUBLIC_URL` come from it;
   - `serverDomainStage`: `off`, `dns` (the `CNAME` to `unimcp-web`'s default address and `TXT asuid.<label>`), `hostname` (also the hostname on `unimcp-web`, not bound, and the managed certificate `Microsoft.App/managedEnvironments/managedCertificates` with CNAME validation), `live` (the certificate bound with SNI, and `PUBLIC_URL` `https://<label>.<zone>`). The binding is two steps (add the hostname, then bind the certificate once it is issued; [managed certificates](https://learn.microsoft.com/en-us/azure/container-apps/custom-domains-managed-certificates)), so each stage is its own Infra run;
   - HTTP redirects to HTTPS on every hostname (`allowInsecure: false`);
   - HSTS: [security](../engineering/security.md#infrastructure) already has `web` send `Strict-Transport-Security` on every response when `PUBLIC_URL` is `https` ([T066](T066-security-review.md)), which covers the login, consent and disconnect pages on the new host. Nothing to add.
5. Prove the flow on production with the final hostname, before the student launch:
   1. The certificate is issued and the page loads over HTTPS with a valid certificate.
   2. `/healthz` answers.
   3. The OAuth metadata shows the custom issuer.
   4. The owner adds the connector again with the new address.
6. Document in [operations: hosting](../engineering/operations.md#hosting):
   - the domain and DNS records;
   - that managed certificates renew themselves while the `CNAME` points at the app, and break if it is removed.

When `PUBLIC_URL` switches, the website still shows the old server address until its `SERVER_URL` changes ([T108](T108-website-custom-domain.md) step 4), so that one-line site change goes out right after the `live` stage.

## Acceptance criteria

- [x] The domain is bought and its DNS is set up, with no personal data in public WHOIS (registrar privacy on). `unimcp.online`, Spaceship, privacy on; Azure DNS zone in `rg-unimcp-prod` (owner, 2026-12-22).
- [x] `infra/` can bind a custom domain with an ACA managed certificate and sets `PUBLIC_URL` from it (`serverDomainStage`, [infra/README.md "Custom domain"](../../infra/README.md#custom-domain)).
- [x] The flow was proven on production before the student launch: valid HTTPS certificate, `/healthz` 200, OAuth issuer on the custom domain. Stages `dns` ([#308](https://github.com/pierreofficial/mcp-giu/pull/308), Infra run 51161762867), `hostname` ([#310](https://github.com/pierreofficial/mcp-giu/pull/310), run 51167924149) and `live` ([#311](https://github.com/pierreofficial/mcp-giu/pull/311), run 51175431851) applied on 2026-12-22. After `live`: `connect.giu.unimcp.online` is `SniEnabled` on `unimcp-web` with the managed certificate `unimcp-web-connect-giu`; `https://connect.giu.unimcp.online/healthz` answers 200 with `Strict-Transport-Security`; the OAuth metadata's issuer is `https://connect.giu.unimcp.online/`; `http://` answers 301 to `https://`. The site shows `https://connect.giu.unimcp.online/mcp` since [#312](https://github.com/pierreofficial/mcp-giu/pull/312).
- [x] operations names the domain, the records and the renewal condition.

## Blockers

None. The staged rollout finished on 2026-12-22 (acceptance criteria).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which domain name, and which registrar? Suggested: a short neutral name that doesn't suggest GIU runs the service (for example around `unimcp`). | Answered | `unimcp.online`, bought on Spaceship on 2026-12-22 with WHOIS privacy on; DNS in Azure DNS. The domain is generic, one subdomain per university: website `giu.unimcp.online`, server `connect.giu.unimcp.online`, bare domain redirecting to the website ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)). (owner, 2026-12-22) |
| Q2 | TLS: Caddy or the platform's certificates? | Answered | ACA's free managed certificate on the custom domain; production uses the free `azurecontainerapps.io` domain until then, with only the owner's account ([D15](../tdr/D15-azure-container-apps-hosting.md#tls-and-domain)). (owner, 2026-12-20) |
