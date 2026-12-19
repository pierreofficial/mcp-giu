---
name: run-task
description: Use when the user asks to do, build or finish a task (or a new requirement) end to end. Orchestrates the other skills by itself - create-task or plan-task until the task is Ready, then implement-task, then review-task with fixes until clean, then open-pr. Stops only for a real blocking question, records the answer in the task, and continues on its own.
---

# Run a task end to end

Runs the whole workflow without waiting for the user between steps. It uses the other skills; it doesn't replace them. Follow each skill completely when you reach it.

**Input:** a task ID (`T021`), or a new requirement from the user.

## When to stop and ask

Stop only for a **real blocking question**:
- an unclear or undecided requirement (an open question in the task);
- an unexpected finding while implementing (see [`implement-task`](../implement-task/SKILL.md#5-stop-on-anything-unexpected));
- a review defect whose fix needs a decision (see [`review-task`](../review-task/SKILL.md#6-fix-the-findings));
- an external blocker the user must resolve (for example the hosting provider).

When you stop:
1. Record the question in the task's Open questions table and set the task `Blocked` (task file, README line and project `Status`).
2. Ask the user all the questions of that moment in one message.
3. Record each answer (Status `Answered`, the answer, the date) and update the task and its issue.
4. Set the status back (task file, README line and project) and **continue by yourself** from the step you stopped at. Don't ask "shall I continue?".

Don't stop for anything else: progress reports, choices the docs already make, or clear fixes.

## Keep GitHub in sync

Each task has a GitHub issue (`issue:` in the front matter) in the [MCP GIU project](https://github.com/users/pierreofficial/projects/4). Its project `Status` always matches the task file: every skill sets it when it changes the task's status (`Ready`, `Blocked`, `In Progress`, `In Review`), using the [commands in docs/tasks/README.md](../../../docs/tasks/README.md#commands). `Done` is set automatically when the PR merges. The task file holds the details; the issue holds the user story, summary, status and PR link ([source of truth](../../../docs/tasks/README.md#github-issues-and-project)).

## Steps

```mermaid
flowchart TD
    Start([Task ID or requirement]) --> New{Task exists?}
    New -- no --> Create[create-task]
    New -- yes --> Ready{Status Ready?}
    Create --> Ready
    Ready -- no --> Plan[plan-task]
    Plan --> Ready
    Ready -- yes --> Impl[implement-task]
    Impl --> Review[review-task]
    Review --> Clean{Findings?}
    Clean -- yes --> Fix[Fix, re-test]
    Fix --> Review
    Clean -- no --> PR[open-pr]
    PR --> End([In Review, PR linked])
```

### 1. Get a Ready task

1. **New requirement:** run [`create-task`](../create-task/SKILL.md). If it finds a similar task, it asks the user what the difference is first.
2. **Existing task:** read it and its line in [`docs/tasks/README.md`](../../../docs/tasks/README.md).
   - `Done` or `In Review`: stop and tell the user (give the PR link).
   - `In Progress`: continue from where it stopped (check the branch and the ticked criteria), at step 2 or 3.
   - `Blocked` or not fully planned: run [`plan-task`](../plan-task/SKILL.md).
3. Every task in `depends_on` must be `Done`. If one isn't, ask the user whether to run that task first; if yes, run this skill on it, then come back.
4. Ask the open questions, record the answers, and continue when the task is `Ready`. A blocker that only the user or a third party can resolve (provider, domain, beta group) ends the run: report it.

### 2. Implement

Run [`implement-task`](../implement-task/SKILL.md): drift check, `In Progress`, implementation, tests, every acceptance criterion ticked with evidence.

### 3. Review and fix

Run [`review-task`](../review-task/SKILL.md), including [`pre-pr-security-check`](../pre-pr-security-check/SKILL.md). Fix every finding and review again, until a full pass finds nothing and the tests pass.

### 4. Open the pull request

Run [`open-pr`](../open-pr/SKILL.md): one task per PR, title `TXXX: <task title>`, the structured description with `Closes #<issue>`, task and project `Status` set to `In Review`, and the PR link in the task.

### 5. Report

Tell the user in a few lines:
- the PR link;
- the acceptance criteria met;
- the questions asked and their answers;
- any follow-up tasks created.

The task becomes `Done` when the PR merges ([open-pr](../open-pr/SKILL.md#7-when-the-pr-merges)).

## Checklist

- [ ] Task exists and is `Ready` (created or planned; questions answered and recorded)
- [ ] Dependencies `Done`
- [ ] `implement-task` complete; every criterion ticked with evidence
- [ ] `review-task` clean, including `pre-pr-security-check`
- [ ] `open-pr` done; task `In Review` with the PR link; PR body has `Closes #<issue>`
- [ ] Project `Status` matched the task file at every step
- [ ] Stopped only for real blocking questions; every answer recorded
- [ ] User given the PR link and a short report
