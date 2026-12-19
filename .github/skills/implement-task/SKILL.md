---
name: implement-task
description: Use to implement a Ready task from docs/tasks/. Reads the task and its PRDs, checks the current code for drift or missing pieces, sets the task In Progress, implements it, runs the tests and checks every acceptance criterion. Stops and asks the user on anything unexpected, recording the question in the task.
---

# Implement a task

**Input:** a task ID whose status is `Ready`.

## Before you start

- The task must be `Ready`. If it is `Blocked`, run [`plan-task`](../plan-task/SKILL.md) first, or stop and report its open questions and blockers.
- Every task in `depends_on` must be `Done`. If one isn't, stop and tell the user which one.

## Steps

### 1. Read

1. The task file, all of it.
2. Its PRDs and decision records, and the engineering sections it links.
3. [AGENTS.md](../../../AGENTS.md) and the skills the How steps name.

### 2. Check the current code for drift

1. Create the branch from the latest `main`: `task/TXXX-short-slug`, using the same slug as the task file.
2. Read the code the task touches, and the code its `depends_on` tasks produced.
3. Look for:
   - **drift:** the code or schema differs from what the docs or the task describe;
   - **missing pieces:** something a `Done` dependency should have provided is absent;
   - **already done:** part of the task already exists.
4. If anything you find changes the plan, treat it as unexpected (step 5).

### 3. Set the status

Set `status: In Progress` in the task's front matter and in its line in [`docs/tasks/README.md`](../../../docs/tasks/README.md). Commit this as the first commit on the branch.

Set the project `Status` of the task's issue (`issue:` in the front matter) to `In Progress` with the [commands in docs/tasks/README.md](../../../docs/tasks/README.md#commands), and read it back. The task file and the project always show the same status.

### 4. Implement

1. Follow the How steps in order.
2. Write the test for each acceptance criterion with the code (test first where practical). Fixtures are synthetic ([testing](../../../docs/engineering/testing.md#fixtures)).
3. Use the skills the steps name: [`add-cms-parser`](../add-cms-parser/SKILL.md), [`add-mcp-tool`](../add-mcp-tool/SKILL.md), [`live-cms-testing`](../live-cms-testing/SKILL.md).
4. Update every doc the change affects, in the same branch: PRD, decision record, engineering doc, dev-setup.
5. Make small, focused commits with clear messages that start with the task ID (`TXXX: Add notifications parser`).
6. Don't add anything the task doesn't ask for.

### 5. Stop on anything unexpected

Unexpected means any of these:
- the CMS behaves differently from [cms-reference](../../../docs/engineering/cms-reference.md);
- the docs contradict each other or the task;
- a choice is needed that no doc or recorded answer makes;
- the work needs changes outside the task's scope;
- an acceptance criterion can't be met as written.

When it happens:
1. Stop implementing.
2. Add the question to the task's Open questions table (Status `Open`) and set the status to `Blocked` in the task, its README line and the project ([commands](../../../docs/tasks/README.md#commands)).
3. Ask the user, with what you found and the options.
4. Record the answer in the row (Status `Answered`, the answer, the date), and update How and the criteria if needed. Update the issue's checklist and open questions to match.
5. Set the status back to `In Progress` (task, README line and project) and continue.

### 6. Verify

1. Run the full test suite with the command in [dev-setup](../../../docs/engineering/dev-setup.md). Run it inside the Docker image when LibreOffice or the worker is involved.
2. Run the live check if the task asks for one ([`live-cms-testing`](../live-cms-testing/SKILL.md)).
3. Check **every** acceptance criterion one by one. Tick it (`- [x]`) only with evidence: the test name, the command and its result, or what was observed.
4. If a criterion isn't met, keep working on it. If it can't be met as written, go to step 5.

### 7. Hand over

The implementation is complete only when **every** acceptance criterion is ticked and the tests pass. Then hand over to [`review-task`](../review-task/SKILL.md). The status stays `In Progress`: [`open-pr`](../open-pr/SKILL.md) sets `In Review`, and the task becomes `Done` when its PR merges ([statuses](../../../docs/tasks/README.md#statuses)).

## Checklist

- [ ] Task `Ready`; dependencies `Done`
- [ ] Task, PRDs, decision records and linked docs read
- [ ] Code checked for drift and missing pieces
- [ ] Status `In Progress` in the task, the README line and the project
- [ ] How followed; tests written; docs updated; nothing extra added
- [ ] Unexpected findings stopped, recorded and answered
- [ ] Full test suite passes
- [ ] Every acceptance criterion ticked with evidence
