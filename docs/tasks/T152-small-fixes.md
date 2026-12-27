---
id: T152
title: Small infrastructure, typing and lockfile fixes
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D15, D17]
depends_on: [T108]
pr: "https://github.com/pierreofficial/mcp-giu/pull/366"
issue: 365
---

# T152: Small infrastructure, typing and lockfile fixes

**Related:** [P12](../prd/P12-public-website.md), [D15](../tdr/D15-azure-container-apps-hosting.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#2-domains)  
**Engineering:** [operations: website](../engineering/operations.md#website), [infra/README.md "Website domain"](../../infra/README.md#website-domain)  
**Depends on:** [T108](T108-website-custom-domain.md)

## What

Three small, independent problems: every Infra run removes the redirect from `unimcp.online` to `giu.unimcp.online`, the types-openpyxl update fails the type check, and three packages in the website's lockfile point to a private feed.

## Why

Owner request (2026-12-27): fix all the known problems. Each fix is too small for a task of its own.

## How

Two pull requests, because merging anything under `site/` publishes the website.

1. **The redirect** (first pull request). The default domain was set by hand ([T108](T108-website-custom-domain.md) step 5), and Bicep's `giu` custom domain didn't mention it, so each Infra run cleared it. `siteSubdomain` in `infra/main.bicep` now has `isDefault: true`. No published API version declares the property, up to `2025-03-01`, but Azure accepted it with `2024-11-01` when the redirect was repaired by hand. Bicep's warning BCP037 is therefore turned off for that line only.
2. **types-openpyxl 3.1.5.20261220** (first pull request, replaces Dependabot's [#359](https://github.com/pierreofficial/mcp-giu/pull/359)). Its stubs type `iter_rows` for read-only sheets, so the `type: ignore` in `extract/xlsx.py` is no longer needed and mypy rejects it.
3. **The website's lockfile** (second pull request, [#367](https://github.com/pierreofficial/mcp-giu/pull/367)). Three `resolved` URLs in `site/package-lock.json` move from the private feed to `registry.npmjs.org`, with the same versions and integrity hashes. The same pull request clears six Dependabot alerts for `domutils` 3.2.2 (fixed in 4.1.0) with an `overrides` entry `"css-select": "^7.0.0"` in `site/package.json`. `domutils` comes in through `astro` → `svgo` → `css-select`, and the newest `svgo` (4.1.0) still asks for `css-select` 6, which needs `domutils` 3. `css-select` 7 is made for `domutils` 4. The entry can go once `svgo` asks for `css-select` 7. A log of the modules Node loads during `astro build` has none from `svgo`, `css-select` or `domutils`: Astro loads `svgo` only for its SVG optimizer, which the site doesn't turn on.
4. **A CI check for private feeds** (second pull request). npm on the development PC writes the private feed's URL into every new lockfile entry, so the problem would come back. `scripts/check_lockfile_registries.py` runs in the CI job "Lint, format and type check" and fails if `uv.lock` or `site/package-lock.json` downloads from anywhere but the public registries.

## Acceptance criteria

- [x] `infra/main.bicep` marks `giu.<zone>` as the default domain, `bicep build` passes without warnings, and the docs no longer call it a portal-only step.
- [x] types-openpyxl is 3.1.5.20261220 in `uv.lock` with only pypi.org and files.pythonhosted.org URLs, and `mypy` passes in CI.
- [x] No private feed URL is left in the repository, the three packages keep their versions and integrity hashes, and the site builds (second pull request).
- [x] `domutils` is at least 4.1.0 in `site/package-lock.json`, `npm audit` in `site/` reports no vulnerabilities, and the built site is the same as before (second pull request).
- [x] CI fails when a lockfile has a private feed URL: the check fails on the `site/package-lock.json` from before this task's second pull request and passes on the fixed one.

After the next Infra run with `apply`, check that `https://unimcp.online/` still answers `301` to `https://giu.unimcp.online/` ([infra/README.md](../../infra/README.md#rollout), step 5). Only that run can prove the first fix.

## Blockers

None.

## Open questions

None.
