---
name: open-pr
description: Use to open the pull request for a finished and reviewed task. One task per PR, on a task/TXXX-short-slug branch, with focused commits, the title "TXXX: <task title>", and a clear description that always includes "Closes #<issue>" (summary, linked task issue and docs, changes by area, why, acceptance criteria with evidence, testing, migrations, risks, open questions). Runs pre-pr-security-check first, uses the @pierreofficial account, then sets the task and its project Status to In Review and links the PR in the task file.
---

# Open a pull request

**Input:** a task ID whose implementation passed [`review-task`](../review-task/SKILL.md), with every acceptance criterion ticked.

## Rules

- **One task per PR.** If the branch contains work for another task, move it to that task's branch first.
- **Never add an agent assessment block** to the description.
- **Never include credentials or personal data** in the title, the description, commits or screenshots ([AGENTS.md](../../../AGENTS.md)).

## Steps

### 1. Check the branch and commits

1. The branch is named `task/TXXX-short-slug`, the same slug as the task file. Rename it if not: `git branch -m task/TXXX-short-slug`.
2. The branch is up to date with `main`: `git fetch origin; git rebase origin/main`, then re-run the tests.
3. The commits are focused, and each message is clear and starts with the task ID (`TXXX: Parse the notifications feed`). Squash "fix typo" or "wip" commits into the commit they belong to.
4. Every commit ends with this trailer:
   ```
   Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>
   ```

### 2. Run the security check

Run [`pre-pr-security-check`](../pre-pr-security-check/SKILL.md). Don't open the PR until every item passes.

### 3. Update the task before opening

Make these edits in one commit (`TXXX: Set status In Review`):
- set `status: In Review` in the task's front matter;
- set the status to `In Review` in its line in [`docs/tasks/README.md`](../../../docs/tasks/README.md).

The PR link is added after the PR exists (step 6).

### 4. Write the description

Write it to a file (`$env:TEMP\pr-TXXX.md`) with this template. Leave out a section only where it says "if any" and there is nothing to say.

```markdown
## Summary

<Two or three sentences: what this PR does for students or for the project.>

## Linked docs

Closes #<issue>

- Task: [TXXX](docs/tasks/TXXX-short-slug.md)
- PRDs: [Pxx](docs/prd/Pxx-....md)
- Decisions: [Dxx](docs/tdr/Dxx-....md)

## What changed

### <Area, for example CMS client>
- <Change>

### <Area, for example MCP tools>
- <Change>

### Docs
- <Docs updated>

## Why

<The problem from the task's What and Why, and any decision recorded in its open questions.>

## Acceptance criteria

- [x] <Criterion copied from the task>: <evidence: test name, command and result, or observation>
- [x] <Criterion>: <evidence>

## How it was tested

- <Test suite command and result>
- <Live check, if any, without personal data>
- <Review summary from review-task>

## Migrations and DB changes

<Migration name and what it changes, or "None.">

## Risks and follow-ups

- <Risk, or follow-up task ID>

## Open questions

<Questions still open for the reviewer, if any. Questions answered during the task are in the task file.>
```

Group "What changed" by area (for example: CMS client, parsers, MCP tools, worker, storage, auth, docs), not by file.

The line `Closes #<issue>` is required, with `<issue>` taken from the task's `issue:` front matter. It links the PR to the task's issue and closes the issue when the PR merges. If the task has no `issue:` yet, create the issue first ([create-task](../create-task/SKILL.md), step 7).

### 5. Push and open the PR

Use the @pierreofficial account for every `git push` and `gh` call:

```powershell
$env:GH_HOST = "github.com"
$env:GH_TOKEN = $env:COPILOT_GH_ACCOUNT_github_2E_com_pierreofficial
gh auth setup-git
git push -u origin task/TXXX-short-slug
gh pr create --repo pierreofficial/mcp-giu --base main --head task/TXXX-short-slug `
  --title "TXXX: <task title>" --body-file $env:TEMP\pr-TXXX.md
```

The title is exactly `TXXX: <task title>`, using the title from the task's front matter.

### 6. Link the PR and set the project status

1. Set `pr: "<PR URL>"` in the task's front matter.
2. Commit it (`TXXX: Link pull request`) and push.
3. Set the issue's project `Status` to `In Review` with the commands in [docs/tasks/README.md](../../../docs/tasks/README.md#commands), and read it back. Do this **after** the PR exists, because the "Pull request linked to issue" workflow may change the status when the PR is linked. The issue shows the PR under Development through `Closes #<issue>`.
4. Read the PR back with `gh pr view <number> --repo pierreofficial/mcp-giu`. Check the title, that every section is there, that `Closes #<issue>` is present, that there is no assessment block, and that nothing sensitive is included.
5. Delete `$env:TEMP\pr-TXXX.md`.

### 7. When the PR merges

The task becomes `Done` when its PR merges. Just before merging, push one last commit to the PR branch that sets `status: Done` in the task and in its README line (`TXXX: Set status Done`), then merge. The project's built-in workflows close the issue and set its `Status` to `Done` automatically; check that they did. If the PR is closed without merging, set the task back to `Ready` (or `Blocked` if questions were opened) on `main`, and set the project `Status` to match.

## Checklist

- [ ] One task only; branch `task/TXXX-short-slug`, rebased on `main`
- [ ] Focused commits with clear messages and the Co-authored-by trailer
- [ ] `pre-pr-security-check` passes
- [ ] Title `TXXX: <task title>`
- [ ] Description follows the template, with `Closes #<issue>`; acceptance criteria ticked with evidence
- [ ] No assessment block, credentials or personal data
- [ ] Opened with the @pierreofficial account
- [ ] Task `In Review` (task file and README line) and `pr:` set to the PR URL
- [ ] Project `Status` of the issue set to `In Review` and read back
