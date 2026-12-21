---
id: T103
title: Website scaffold and deploy pipeline
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/244"
issue: 231
---

# T103: Website scaffold and deploy pipeline

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [operations: website](../engineering/operations.md#website), [design-system: website](../engineering/design-system.md#website)  
**Depends on:** none

## What

Create the empty website and the way it ships:

- an Astro + Starlight project in `site/` (Q1);
- the Static Web App in Bicep;
- a GitHub Actions workflow that checks every PR, deploys a preview for PRs from this repository, and deploys `main` to production on the free `*.azurestaticapps.net` address.

The pages hold placeholder text only. The content comes in [T104](T104-landing-page-and-site-design.md) and the tasks after it.

## Why

Every other website task needs a project to write into and a pipeline to ship it ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md) decisions 1, 3 and 5).

## How

1. Create the Astro project with the Starlight integration in `site/` (Q1), Node LTS, npm, lockfile committed. Add the routes from [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#3-framework-and-layout) decision 3.4 as placeholders: a custom `/` page outside Starlight and the Starlight pages.
2. Put the server address in one constant `SERVER_URL` (D17 decision 2.4), set to production's current `*.azurecontainerapps.io` address.
3. Add `site/public/staticwebapp.config.json` with the headers, the 404 page and the redirects from D17 decision 1.3. Check that the CSP allows Starlight's Pagefind search with `'self'` only.
4. Add to `infra/`:
   - the Static Web App `swa-unimcp-prod`, Free plan, West Europe (check the region list at deploy time; West Europe refused new Static Web Apps on 2026-12-21, so it is in East US 2);
   - the identity `id-unimcp-site-deploy`, federated with the GitHub environment `website`, with Contributor on the Static Web App only.
   Add both to the [Azure resources](../engineering/operations.md#azure-resources) table. The owner applies it with the existing `infra.yml` workflow.
5. Add `.github/workflows/site.yml` per D17 decision 5:
   - path filters on `site/**`, the workflow file and the tools JSON;
   - PR: `npm ci`, `astro check`, build, link check, then a preview deploy for branches in this repository;
   - `main`: the same checks, then production, automatically with no approval step (Q2), so the `website` environment has no required reviewer;
   - the deployment token read at run time through OIDC and `az staticwebapp secrets list`, masked, never stored;
   - before the owner sets up the identity (repository variable unset), the deploy steps skip without failing, like `deploy.yml`.
6. Add the budget checks from [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion) (Lighthouse CI on a mobile profile against the built site, and a check that no page requests a third-party host). Until T104 they run against the placeholders.
7. Record the licence of every runtime package (Astro, Starlight, GSAP, fonts) in `site/README.md`.
8. Document the site in [operations: website](../engineering/operations.md#website): workflow, identity, preview environments, and how to roll back (redeploy the previous commit).

## Acceptance criteria

- [ ] `npm ci && npm run build` in the site folder builds the placeholder site, and `astro check` passes.
- [ ] A PR touching the site gets the checks; a PR from a branch in this repository gets a preview URL; a PR that touches only Python code doesn't run the site workflow.
- [ ] A merge to `main` deploys the site to `https://<name>.azurestaticapps.net` (once the owner has applied the infrastructure) automatically, with no approval step (Q2).
- [ ] The response headers include the CSP, HSTS and `Referrer-Policy: no-referrer`; an unknown path returns the custom 404.
- [ ] No deployment token is stored in GitHub secrets.
- [ ] Lighthouse CI and the third-party request check run in the workflow.

## Blockers

- The owner applies the Bicep change and creates the `website` GitHub environment and repository variable (owner step, as in [`infra/README.md`](../../infra/README.md)). The task can be implemented and merged before; the deploy steps skip until then.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Where does the site's code live? Suggested: `site/` in this repository, so a tool change and its docs land in one PR ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#options-considered)). Alternative: a separate repository. | Answered | `site/` in this repository. (owner, 2026-12-21) |
| Q2 | Does a merge to `main` deploy the site automatically, or after the owner approves, like the server? Suggested: automatically. The site is static, holds no data, and every change is already reviewed in its PR with a preview. | Answered | Automatically on merge to `main`, with no approval step; pull requests get preview deploys. (owner, 2026-12-21) |
