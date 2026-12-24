---
id: D17
title: Static website on Azure Static Web Apps with Astro and Starlight
status: Proposed
date: 2026-12-21
deciders: pierreofficial
related_prds: [P12, P08, P07]
supersedes: null
superseded_by: null
---

# D17: Static website on Azure Static Web Apps with Astro and Starlight

## Context

[P12](../prd/P12-public-website.md) asks for a public website: a landing page, per-client guides, example prompts, a tools reference, the privacy and terms pages, and an FAQ. It has to be on our own domain, have no trackers, be fast on a phone, and look high-end.

Facts that shape the decision:

- **The server is on Azure Container Apps** in `rg-unimcp-prod`, Switzerland North ([D15](D15-azure-container-apps-hosting.md)). It serves only the login, consent and disconnect pages. Its privacy link (`/privacy`, `src/giu_cms_mcp/web/login.py`) points to a page that doesn't exist yet.
- **The server URL is hard to change.** `PUBLIC_URL` is the OAuth issuer and the only `Host` accepted on `/mcp`. Every student's connector holds it, so changing it after launch forces every student to reconnect ([T068](../tasks/T068-domain-and-https.md)). The domain is `unimcp.online`, bought by the owner on 2026-12-22 (T068 Q1).
- **The content is static.** No page needs a backend, a login or a database. The tools reference can be built from the server's tool list ahead of time.
- **Directory listings.** The Claude and ChatGPT app directories ask for a website, a privacy policy URL and a support contact.
- **Owner decisions (2026-12-21):**
  - a separate static site on Azure Static Web Apps (Free), not inside the MCP server and not GitHub Pages;
  - the site on the root domain and the server on `mcp.<domain>` (superseded on 2026-12-22, below);
  - Astro with Starlight;
  - English only;
  - the privacy page ([T070](../tasks/T070-privacy-and-risk-page.md)) and the student guide ([T071](../tasks/T071-student-guide.md)) move to the website;
  - plan first, deploy after;
  - the visual goal and the design skills in [Design and motion](#design-and-motion).
- **Owner decision (2026-12-22), domain layout:** the domain `unimcp.online` is generic, so it can later serve several universities, one subdomain each. For GIU the website is on `giu.unimcp.online` and the server on `connect.giu.unimcp.online` ("connect" rather than "mcp": it doesn't repeat "mcp" and says what it is to students who aren't technical). The bare `unimcp.online` redirects to `https://giu.unimcp.online` for now. This replaces "site on the bare domain, server on `mcp.<domain>`" ([2. Domains](#2-domains)).

## Decision

**We build the public website with Astro and Starlight in `site/` in this repository, and host it as a static site on Azure Static Web Apps (Free) on `giu.unimcp.online`. The MCP server moves to `connect.giu.unimcp.online`; the bare domain redirects to the site (owner, 2026-12-22).**

```mermaid
flowchart LR
    student["Student's browser"] -->|"https://giu.unimcp.online"| swa["Static Web Apps (Free)<br/>site: landing, guides,<br/>privacy, tools, FAQ"]
    client["AI client"] -->|"https://connect.giu.unimcp.online/mcp"| aca["Container Apps<br/>unimcp-web"]
    aca -->|"footer, privacy links,<br/>/privacy redirect"| swa
    swa -->|"server URL, deep links"| client
    gha["GitHub Actions"] -->|"build, deploy<br/>(OIDC token)"| swa
    py["Server tool list"] -->|"tools.json at build"| gha
```

### 1. Hosting

1. One Azure Static Web Apps resource, Free plan, `swa-unimcp-prod`, in `rg-unimcp-prod`, defined in `infra/` (Bicep). Static Web Apps is offered in a few regions only, not Switzerland North. The resource goes in East US 2: the region holds only the resource's metadata, and the files are served from Azure's global edge. No Azure Functions API. (The plan was West Europe; on 2026-12-21 it refused new Static Web Apps for this subscription ("not accepting new customers"). The other Static Web Apps regions are in the US and East Asia, and since the region holds only metadata, [T103](../tasks/T103-website-scaffold-and-deploy.md) used East US 2.)
2. The Free plan gives free automatic TLS, 2 custom domains, 3 preview environments and 250 MB per app, with no SLA ([plans](https://learn.microsoft.com/en-us/azure/static-web-apps/plans)). The site needs exactly 2 domains: `giu.unimcp.online` and the bare `unimcp.online`, which redirects to it. A `www` host would be a third, so there is none; another university's site needs its own Static Web App (2 more free domains) or the Standard plan. The missing SLA is acceptable: the MCP server keeps working when the site is down.
3. Security headers and redirects live in `site/public/staticwebapp.config.json`:
   - a strict Content Security Policy with `'self'` only, no third-party hosts;
   - HSTS, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, and `frame-ancestors 'none'`;
   - a custom 404 page;
   - the bare domain redirects to `giu.unimcp.online`. (Static Web Apps config can't match on host name, so [T108](../tasks/T108-website-custom-domain.md) does this with the app's default-domain setting.)

### 2. Domains

Owner decision 2026-12-22, replacing the layout of 2026-12-21 (site on the bare domain, server on `mcp.<domain>`). The domain `unimcp.online` is generic, so each university gets its own subdomain; GIU's is `giu.`.

1. **Website:** `https://giu.unimcp.online/`. The bare `unimcp.online` redirects to it for now; it could later become a page listing the universities.
2. **MCP server:** `https://connect.giu.unimcp.online/mcp`, with the login, consent and disconnect pages on the same host. [T068](../tasks/T068-domain-and-https.md) sets this up before the beta launch, so students only ever add the final address. The label `connect.giu` is one Bicep parameter (`serverHostLabel`).
3. **DNS:** an Azure DNS zone `unimcp.online` in `rg-unimcp-prod` (the owner's choice; created 2026-12-22 and adopted in Bicep) holds every record:
   - `connect.giu`: T068's `CNAME` to the web app plus `asuid.connect.giu` `TXT`;
   - `giu`: a `CNAME` to the Static Web App;
   - the bare domain: an `ALIAS` record to the Static Web App plus its `TXT` validation, for the redirect.
   Apex validation can take up to 72 hours ([apex domains](https://learn.microsoft.com/en-us/azure/static-web-apps/apex-domain-azure-dns)). The website's records are [T108](../tasks/T108-website-custom-domain.md).
4. Until then, the site runs on its free `*.azurestaticapps.net` address and shows the server's current address. The server address is one constant in `site/` (`SERVER_URL`), so the switch is one change.

### 3. Framework and layout

1. **Astro** with **Starlight** for the docs pages (get started, prompts, tools, privacy, terms, FAQ). Starlight gives the sidebar, search (Pagefind, built at build time, no external service), dark mode and accessible defaults. Node LTS and npm; the lockfile is committed.
2. **The landing page is a custom Astro page**, not Starlight's default splash, so its design and its one animated moment are free. The docs pages use Starlight with a theme mapped to the same design tokens, so both feel like one site.
3. **Folder:** `site/` in this repository, so a tool change and its docs land in the same PR. Its own `package.json`; the Python project is unchanged. (Confirmed by the owner, [T103](../tasks/T103-website-scaffold-and-deploy.md) Q1.)
4. **Routes:** `/` (landing), `/get-started/` with one page per client, `/prompts/`, `/tools/`, `/privacy/`, `/terms/`, `/faq/`, `/notifications/` (Telegram notifications, [T125](../tasks/T125-notifications-privacy-and-website.md)). The privacy page keeps the anchors the server links to (`#password`).
5. **Every asset is self-hosted:** fonts (from npm packages, with their licence), images, GSAP and Three.js are bundled at build time. No CDN, no tracker, no third-party request from any page ([design-system](../engineering/design-system.md#website)).

### 4. Tools reference data

1. A script `scripts/export_tools.py` builds the server with `create_server(...)`, calls `list_tools()` (as [`tests/integration/test_isolation.py`](../../tests/integration/test_isolation.py) already does), and writes `site/src/data/tools.json`: each tool's name, title, description, input schema and annotations, plus whether it needs grade access.
2. The JSON is committed, so the site builds without Python. A pytest regenerates it in memory and fails if the committed file differs, so a tool change without a regenerated file fails CI. This is [T105](../tasks/T105-generated-tools-reference.md).

### 5. Build and deploy

1. A workflow `.github/workflows/site.yml` runs when `site/` (or `tools.json`) changes:
   - **On a pull request:** install, `astro check`, build, link check, and the budgets in [Design and motion](#design-and-motion). For PRs from branches in this repository it also deploys a preview environment (the Free plan has 3), so the owner can look at a change before merging; the preview is removed when the PR closes. PRs from forks and from Dependabot only build ([T146](../tasks/T146-website-deploys-and-previews.md)).
   - **On a push to `main`:** the same checks, then deploy to production. Automatically, with no approval step: the site is static, holds no data, and every change is reviewed in its PR with a preview (owner, 2026-12-21, [T103](../tasks/T103-website-scaffold-and-deploy.md) Q2).
2. **No stored deployment token.** The job logs in to Azure with OIDC (GitHub environment `website`, a new identity `id-unimcp-site-deploy` with Contributor on the Static Web App only), reads the deployment token at run time with `az staticwebapp secrets list`, masks it, and passes it to `Azure/static-web-apps-deploy` with `skip_app_build` after our own build.
3. The server's `deploy.yml` and `ci.yml` don't change.
4. The first deploy goes to the `*.azurestaticapps.net` address. The custom domain comes with T108.

### Design and motion

The owner's visual goal (2026-12-21): **high-end, professional, with animation.** References: [apple.com](https://www.apple.com/) and the Dribbble shot ["Ledgerline — B2B Finance Website Design"](https://dribbble.com/shots/27858720-Ledgerline-B2B-Finance-Website-Design). The owner confirms the final references and direction from a first concept on a preview URL, before the full build (owner, 2026-12-21, [T104](../tasks/T104-landing-page-and-site-design.md) Q3).

**Agent skills the build sessions use** (owner decision), each with one role so their tastes don't conflict:

| Skill | Source and licence | Role |
|---|---|---|
| `impeccable` | [pbakaus/impeccable](https://github.com/pbakaus/impeccable), Apache-2.0 | **Lead.** Shape and craft first, then critique, audit and polish. Already available in the app |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills) `skills/frontend-design`, Apache-2.0 | Initial art direction; impeccable extends it |
| `taste-skill` | [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill), MIT | Turns the reference sites and images into a visual direction |
| `ui-ux-pro-max` | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill), MIT | Design-system tokens: palette, type pairing, spacing |
| Emil Kowalski's skills | [emilkowalski/skills](https://github.com/emilkowalski/skills), MIT | Motion feel and timing: `choreograph`, `review-animations`, `animation-performance`, `fix-layout-shift`, `remove-animations` |
| GSAP skills | [greensock/gsap-skills](https://github.com/greensock/gsap-skills), MIT | The hero sequence and ScrollTrigger |
| `threejs-skills` | [CloudAI-X/threejs-skills](https://github.com/CloudAI-X/threejs-skills), MIT | Only for an optional 3D/WebGL accent in the hero |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) `skills/web-design-guidelines`, MIT | The review gate before each deploy: accessibility, focus, motion, performance |

The skills are **not vendored** into this repository. A build session fetches each one at the commit pinned in [T104](../tasks/T104-landing-page-and-site-design.md#design-skills-pinned) into its own workspace. Moving a pin is a small docs PR.

**Constraints** (the coordinator's recommendations, accepted into this plan; the owner can change them through T104 Q3):

1. **One focal animated moment, on the landing page:** a demo chat. A student asks for a revision sheet, then `list_files` and `read_file` run ("Read pages 1–23 of 60…"), CMS files flow to the AI, and the answer streams in. Its content is made up ([T104](../tasks/T104-landing-page-and-site-design.md) Q2).
2. **Everything else stays quiet:** hover and focus states, and Astro View Transitions between pages.
3. **One motion runtime:** GSAP (with ScrollTrigger) for the hero and scroll, plus CSS and View Transitions. No second animation library.
4. **Three.js is optional:** lazy-loaded, only on desktop with WebGL, with a static fallback, and never on the path to LCP.
5. **Reduced motion:** with `prefers-reduced-motion: reduce`, the demo shows its final state without motion and View Transitions are off. With JavaScript off, the same final state is in the HTML.
6. **Budgets, checked in CI on a mobile profile** (on every page of the built site; [T103](../tasks/T103-website-scaffold-and-deploy.md) widened this from the landing page and one docs page, since checking all pages costs little):
   - Lighthouse performance, accessibility and best practices at least 90;
   - LCP under 2.5 s and CLS under 0.1;
   - landing-page JavaScript at most 120 KB compressed before the optional Three.js chunk (the number is checked against the first concept in T104 and recorded in [design-system](../engineering/design-system.md#website)).
7. **WCAG 2.2 AA**, as for the server's pages ([design-system](../engineering/design-system.md#principles)).
8. **Licences:** fonts must allow self-hosting (for example SIL OFL). GSAP and its plugins, ScrollTrigger included, are free to use under GreenSock's own standard licence, which is not an open-source licence; T103 records the licence of every runtime package.

## Options considered

**Hosting**

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Azure Static Web Apps (Free) | Free; free TLS on 2 custom domains; PR previews; global edge; same Azure subscription, Bicep and OIDC as the server | No SLA on Free; region list excludes Switzerland North (metadata only) | **Chosen** (owner, 2026-12-21) |
| B: Serve the pages from the MCP server | No new resource | Mixes marketing pages with the OAuth host; every text change is a server deploy; Python HTML templating for a docs site | Rejected |
| C: GitHub Pages | Free, simple | Owner prefers Azure; no PR previews; less control over headers (CSP, HSTS) | Rejected (owner) |
| D: Cloudflare Pages or Netlify | Free, fast | A second cloud account and provider to secure; Netlify adds its own scripts on some features | Rejected |

**Framework**

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Astro + Starlight | Ships zero JavaScript by default; Starlight gives docs navigation, Pagefind search and accessibility; custom pages for the landing | Node toolchain next to Python | **Chosen** (owner, 2026-12-21) |
| B: Docusaurus | Mature docs | React runtime on every page; heavier for a mobile-first site | Rejected |
| C: VitePress | Light, fast | Vue; less freedom for a custom landing page | Rejected |
| D: Next.js | Flexible | Needs more JavaScript and configuration for a static site | Rejected |
| E: Plain HTML | No toolchain | No docs navigation or search; tools reference hard to generate | Rejected |

**Domain layout**

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Generic domain, one subdomain per university: site on `giu.<domain>`, server on `connect.giu.<domain>`, bare domain redirecting to the site | The domain can serve other universities later without a new purchase; both hosts are subdomains (`CNAME`s, [T068](../tasks/T068-domain-and-https.md)) | Longer addresses; the bare-domain redirect uses the Static Web App's second free custom domain | **Chosen** (owner, 2026-12-22) |
| B: Site on the bare domain, server on `mcp.<domain>` | The short address is what students type and share | Ties the domain to one university | Superseded by A (owner, 2026-12-22); chosen on 2026-12-21 |
| C: Server on the bare domain, site on `www` or `docs.` | — | ACA needs an `A` record to an IP that isn't guaranteed static for the bare domain | Rejected |

**Repository**

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: `site/` in this repository | A tool change and its docs ship in one PR; one place for issues | Node files in a Python repo; CI needs path filters | **Chosen** by the owner (T103 Q1) |
| B: A separate repository | Clean separation | Tools JSON has to cross repositories; two places to review | Alternative |

## Consequences

- **Positive:**
  - Students and app directories get a public website, a privacy URL and a support contact.
  - The privacy page and student guide finally have a home (T070, T071).
  - The tools reference can't drift from the code.
  - The server stays small: it serves only OAuth and its three pages.
- **Negative / trade-offs:**
  - One more Azure resource and one more toolchain (Node) to keep updated. The resource is free.
  - The website is English only; the server's own pages were English and Arabic until [T132](../tasks/T132-sign-in-page-redesign.md) made them English only too.
  - The site has no SLA on the Free plan.
  - The server address must be final (`connect.giu.unimcp.online`) before any student connects, which makes T068 a hard dependency of the beta launch.
  - The design ambition costs build time and needs the performance budget to keep it honest on phones.
- **Follow-up work:**
  - Tasks [T103](../tasks/T103-website-scaffold-and-deploy.md) to [T108](../tasks/T108-website-custom-domain.md), with [T070](../tasks/T070-privacy-and-risk-page.md) and [T071](../tasks/T071-student-guide.md) rewritten for the website.
  - T068 serves the server on `connect.giu.unimcp.online`; T108 the site on `giu.unimcp.online`, with the bare domain redirecting to it.
  - Backlog, not part of M13:
    - MCP tool annotations (`readOnlyHint`) so clients can "Always allow" read-only tools once (done in [T109](../tasks/T109-tool-annotations-grades-default.md));
    - the grade-access box ticked by default at sign-in (done in [T109](../tasks/T109-tool-annotations-grades-default.md));
    - app directory submissions;
    - a status page.
  - Revisit if the site needs a backend (forms, accounts) or more than 2 custom domains: the Standard plan, about 9 USD a month.

## Evidence

- Static Web Apps plans and limits: [Azure Static Web Apps hosting plans](https://learn.microsoft.com/en-us/azure/static-web-apps/plans).
- Custom apex domains: [Set up an apex domain in Azure DNS](https://learn.microsoft.com/en-us/azure/static-web-apps/apex-domain-azure-dns).
- Deploy action: [Azure/static-web-apps-deploy](https://github.com/Azure/static-web-apps-deploy).
- Headers and routes: [Configure Azure Static Web Apps](https://learn.microsoft.com/en-us/azure/static-web-apps/configuration).
- Server tool list: `create_server(...).list_tools()` in [`tests/integration/test_isolation.py`](../../tests/integration/test_isolation.py).
- Design skill sources and pinned commits: [T104](../tasks/T104-landing-page-and-site-design.md#design-skills-pinned).

## Open points

- The domain name: [T068](../tasks/T068-domain-and-https.md) Q1.

## Related

- PRDs: [P12](../prd/P12-public-website.md), [P08](../prd/P08-privacy-and-trust.md), [P07](../prd/P07-student-login-and-onboarding.md)
- TDRs: [D15](D15-azure-container-apps-hosting.md) (server hosting, TLS and domain), [D02](D02-hosted-remote-mcp-as-production.md)
- Engineering docs: [design-system: website](../engineering/design-system.md#website), [operations: website](../engineering/operations.md#website)
