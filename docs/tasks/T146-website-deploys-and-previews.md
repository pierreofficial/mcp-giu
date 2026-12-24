---
id: T146
title: Website merges always deploy, Dependabot gets no previews
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/357"
issue: 356
---

# T146: Website merges always deploy, Dependabot gets no previews

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) decision 5  
**Engineering:** [operations: website](../engineering/operations.md#website)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md)

## What

The Site workflow fails or is cancelled for reasons that have nothing to do with the change. After this task, a merge that touches `site/` always reaches production, Dependabot's PRs leave the preview environments to other PRs, and Dependabot no longer proposes a TypeScript version that can't install.

## Why

The owner asked on 2026-12-24 why CI fails and agreed to these fixes. From the run logs:

- **A merge could cancel its own production deploy.** It starts two Site runs in the same second: `push` on `main`, and `pull_request` `closed`. Once a PR is merged, the `closed` run's `github.ref` is `refs/heads/main`, so both were in the group `site-refs/heads/main`, and the `closed` run cancels what is in progress there. After #355 the push run [51507339189](https://github.com/pierreofficial/mcp-giu/actions/runs/51507339189) was cancelled by [51507339254](https://github.com/pierreofficial/mcp-giu/actions/runs/51507339254), and the website kept its old content.
- **Previews failed** with "This Static Web App already has the maximum number of staging environments". The Free plan has 3, and Dependabot's #260 and #261 had held two since 2026-12-22.
- **Dependabot's #262 (TypeScript 7) can't pass:** `@astrojs/check` 0.9.12, the latest release on 2026-12-24, accepts TypeScript 5 and 6 only, so `npm ci` fails with `ERESOLVE`.

## How

1. In [`site.yml`](../../.github/workflows/site.yml), group a PR's runs by PR number and other runs by `github.ref`, both for the workflow and for the `deploy` job. The two can't be equal, so a PR's run never touches a run on `main`.
2. The `deploy` job skips PRs whose author (`github.event.pull_request.user.login`) is `dependabot[bot]`. The author stays the same when someone else updates the branch; `github.actor` doesn't.
3. The `close-preview` job doesn't change: it runs for every PR from this repository, so it also removes the previews Dependabot's PRs already have. When a PR has no preview, the action says "No matching Static Web App environment was found." and succeeds, as it did for #327 ([51201575108](https://github.com/pierreofficial/mcp-giu/actions/runs/51201575108)).
4. In [`dependabot.yml`](../../.github/dependabot.yml), ignore TypeScript 7 and later for `/site`, with a comment that says when to remove the rule.
5. Update the docs that describe previews and the workflow.

## Acceptance criteria

- [x] Closing or merging a PR never cancels or replaces a production Site run on `main`; a new push to a PR, or closing it, still cancels that PR's older run. The file's expressions were evaluated with GitHub's own `@actions/expressions` for each event: a push to `main` gives `site-refs/heads/main`, and every run of PR 400 gives `site-400`, merged or not. The old file gave `site-refs/heads/main` for the merged PR.
- [x] A PR opened by Dependabot runs every build check and deploys no preview, whoever triggers the run (same evaluation: `build` runs and `deploy` skips, with Dependabot or the owner as the actor; the owner's PR still deploys).
- [x] Closing a PR still removes its preview, for Dependabot's PRs too, and doesn't fail when there is no preview (same evaluation, and the log of run 51201575108).
- [x] Dependabot doesn't propose TypeScript 7 for `site/`; TypeScript 6 updates still come. The rule is `>=7.0.0`, and the file is valid against the Dependabot schema. A comment says why and when to remove it.
- [x] The docs that describe previews and the Site workflow say so: [operations](../engineering/operations.md#website), [security](../engineering/security.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md), [P12](../prd/P12-public-website.md) and [`site/README.md`](../../site/README.md).

## Notes

- **Only visible after the merge:** the merge of this task's PR starts both runs on the new file, so the production run must finish and bring the website up to date. Merging #260 and #261 must remove their previews.
- **Previews of a Dependabot PR:** run the branch locally (`npm ci`, `npm run build`, `npm run preview` in `site/`).
- **Rollback:** revert the PR. There is no setting or data to undo.

## Blockers

None.

## Open questions

None.
