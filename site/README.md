# Website

The public website of the GIU MCP server (P12, D17): a landing page plus docs for setup, example
prompts, the tool reference, FAQ and the legal pages. It is a static site built with
[Astro](https://astro.build) and [Starlight](https://starlight.astro.build), served by Azure Static
Web Apps on the Free plan. English only.

## Develop

Node.js 22.23.4 or later, as Astro requires (CI uses the version in `.nvmrc`).

```sh
cd site
npm ci
npm run dev        # http://localhost:4321
```

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with hot reload. Serves no security headers. |
| `npm run build` | Builds to `dist/`, then adds the CSP hashes (below). Always use this, not `astro build`. |
| `npm run preview` | Serves `dist/`. |
| `npm run check` | Type-checks `.astro`, `.ts` and content. |
| `npm run check:links` | Fails on any internal link or `#fragment` in `dist/` that does not resolve, including the `/privacy/#password` address the MCP server links to. |
| `npm run lighthouse` | Lighthouse CI on every page of `dist/` (mobile): performance, accessibility and best practices at least 90, LCP under 2.5 s, CLS under 0.1. Needs Chrome, or `CHROME_PATH` set to Chrome or Edge. |
| `npm run check:third-party` | After `lighthouse`: fails if any page requests anything not served by the site itself. |

CI (`.github/workflows/site.yml`) runs all of these on every pull request that touches `site/`.

## Layout

| Path | Contents |
|---|---|
| `astro.config.mjs` | Site URL, Starlight config, sidebar. |
| `src/config.ts` | Constants shared by pages: the MCP server URL (`SERVER_URL`, the only place it is written), the server name and the VS Code and Cursor install links. |
| `src/pages/index.astro` | The landing page. |
| `src/content/docs/` | The docs pages, Markdown or MDX. `get-started/` holds one guide per app plus signing in and disconnecting. |
| `src/pages/tools.astro` | The tools reference (`/tools/`), a Starlight page built from `src/data/`. |
| `src/data/tools.json` | The MCP server's tools, exported by `uv run python scripts/export_tools.py` from the repo root; never edit it by hand. A Python test fails when it is stale. |
| `src/data/tool-groups.ts` | Which group each tool is listed under on `/tools/`. The build fails on a tool without a group, so add a new tool here. |
| `src/components/` | Starlight overrides (Footer, SocialIcons for the header links) and site components (Disclaimer, `landing/` for the landing page, `guide/` for the guides). |
| `src/components/guide/demos.ts` | The screens of each app's guide illustration (`AppDemo.astro`). When an app renames a menu, change it here and in the guide's written steps. |
| `src/styles/tokens.css` | Design tokens: palette, type, spacing, radius, motion (`docs/engineering/design-system.md`). |
| `src/styles/starlight.css` | Starlight's theme mapped onto the tokens, dark and light. |
| `src/assets/brand/` | Co-brand lockups for the header (from the owner's logo kit). |
| `public/` | Favicons, web manifest and `staticwebapp.config.json`. |
| `scripts/` | Post-build CSP hashing and the CI checks. |

## Security headers

`public/staticwebapp.config.json` sets the headers on every response: a strict Content Security
Policy, HSTS, `nosniff`, `Referrer-Policy: no-referrer`, framing denied. The CSP allows only the
site's own origin. Starlight emits a few small inline scripts (theme, search, sidebar) and
`style` attributes; `scripts/csp-hashes.mjs` hashes them after each build and writes the hashes
into `dist/staticwebapp.config.json`, so the policy needs no `'unsafe-inline'`. The script fails
the build on inline event handlers or `javascript:` URLs, which hashes cannot allow.
`'wasm-unsafe-eval'` is there for Pagefind, the search index. `img-src` also allows `data:`,
because Starlight and Pagefind draw their icons (search, close, result types) as `data:` SVGs in
CSS; images can't run code, and `data:` makes no network request.

Everything is self-hosted: fonts come from `@fontsource-variable/bricolage-grotesque` and
`@fontsource-variable/shantell-sans` and are bundled, and there
are no analytics, CDNs or embeds. `check:third-party` keeps it that way.

## Deploy

`.github/workflows/site.yml` deploys `dist/` with the `id-unimcp-site-deploy` identity (OIDC, no
stored secret): pushes to `main` go to production, and each same-repo pull request, except
Dependabot's, gets a preview environment that is removed when the PR closes. See `docs/engineering/operations.md`, "Website".

## Licences

| Dependency | Licence | Notes |
|---|---|---|
| Astro, Starlight | MIT | |
| Pagefind (via Starlight) | MIT | |
| Bricolage Grotesque (`@fontsource-variable/bricolage-grotesque`) | SIL Open Font License 1.1 | Self-hosted font files. |
| Shantell Sans (`@fontsource-variable/shantell-sans`) | SIL Open Font License 1.1 | Self-hosted font files. |
| sharp | Apache-2.0 | Build time only (image processing), not shipped. |
| Lighthouse CI | Apache-2.0 | CI only. |
| AI app logos (`src/assets/vendors/`) | Trademarks of Anthropic, OpenAI, Google, Anysphere and Microsoft (the VS Code icon) | Official files, unmodified, shown only as "works with" on the landing page and to label that app's guide: its illustration, the sticker beside its title and its Get started card. The VS Code icon is used alone, as [its brand page](https://code.visualstudio.com/brand) allows in tutorials. Not covered by this repository's licence. |
