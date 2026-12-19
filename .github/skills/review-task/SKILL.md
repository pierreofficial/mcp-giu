---
name: review-task
description: Use after implement-task finishes a task and before opening its pull request. Reviews the change against the task, its PRDs and decision records, checks edge cases and what is missing or wrong, runs pre-pr-security-check, and fixes defects. Asks the user, and records the answer, whenever a fix needs a decision.
---

# Review a task

**Input:** a task ID with its implementation on the branch `task/TXXX-short-slug`.

Review the change as if someone else wrote it. The goal is to find what is wrong or missing, not to confirm that it works.

## Steps

### 1. Read

1. The task file, its PRDs and decision records, and the linked engineering docs.
2. The whole diff:
   ```powershell
   git fetch origin
   git --no-pager diff --stat origin/main...HEAD
   git --no-pager diff origin/main...HEAD
   ```

### 2. Check correctness

- Every How step is done as written.
- Every ticked acceptance criterion is really met. Read its test and confirm that it checks the criterion, not something weaker. Re-run the tests.
- Every PRD requirement and decision the task touches is followed, including the non-negotiable rules in [AGENTS.md](../../../AGENTS.md).
- Tool output follows the [design-system conventions](../../../docs/engineering/design-system.md#mcp-tool-output-conventions): format, IDs, chunking and errors.

### 3. Check edge cases

Go through the edge-case table in [`plan-task`](../plan-task/SKILL.md#4-list-edge-cases). For each case that applies, find the code path and the test that covers it. A case with no test is a finding.

### 4. Check what is missing or wrong

- **Missing:**
  - tests for error paths;
  - a migration;
  - a docs update (PRD, decision record, data-model, cms-reference, dev-setup);
  - the README line.
- **Wrong:**
  - code that does more than the task asks (scope creep);
  - duplicated logic;
  - a parser without its structure check;
  - a CMS request outside the `cms` module.

### 5. Run the security check

Run [`pre-pr-security-check`](../pre-pr-security-check/SKILL.md) on the diff. Each failed item is a finding.

### 6. Fix the findings

List every finding. Then, for each one:
- **Clear fix** (the task and docs say what is right): fix it, add or correct the test, and commit.
- **Needs a decision** (the task and docs don't say what is right, or the fix changes scope or a rule):
  1. Stop.
  2. Add the question to the task's Open questions table and set the status to `Blocked` in the task, its README line and the project ([commands](../../../docs/tasks/README.md#commands)).
  3. Ask the user.
  4. Record the answer (Status `Answered`, the answer, the date). Update the issue's checklist and open questions to match.
  5. Set the status back to `In Progress` (task, README line and project), then fix.

After fixing, run the full test suite again and go back to step 2. Repeat until a full pass finds nothing. If the same finding comes back twice, ask the user instead of trying a third fix.

### 7. Summarise

Write a short review summary for the PR description: what was checked, the findings, and how each one was fixed or answered. Then hand over to [`open-pr`](../open-pr/SKILL.md).

## Checklist

- [ ] Diff, task, PRDs and decision records read
- [ ] Every How step and acceptance criterion confirmed with its test
- [ ] Edge cases covered by tests
- [ ] Nothing missing (tests, migrations, docs) and nothing extra
- [ ] `pre-pr-security-check` passes
- [ ] Clear findings fixed; decisions asked, recorded and applied
- [ ] Full test suite passes after the last fix
- [ ] Review summary written
