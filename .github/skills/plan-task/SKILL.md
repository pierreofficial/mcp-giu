---
name: plan-task
description: Use before implementing a task that isn't Ready, or when a task's scope, rules or edge cases are unclear. Asks the user where the scope ends, checks the rules in the related PRDs and decision records, lists edge cases, and refines How and the acceptance criteria into a concrete plan. Records every question and answer in the task; never adds assumptions.
---

# Plan a task

Turns a task into a plan that can be implemented without guessing. Planning changes only the task file (and its line in `docs/tasks/README.md`), never code.

**Input:** a task ID, for example `T021`.

## Rules

The same rules as [`create-task`](../create-task/SKILL.md#rules):
- No assumptions. Anything the docs or the user haven't decided is an open question.
- Every question is asked, and every answer is recorded in the task's Open questions table.
- The task stays `Blocked` until every question is answered and no blocker remains.
- One problem per task. If planning makes it grow, split it.

## Steps

### 1. Read

1. The task file, its `depends_on` tasks and their status.
2. Every PRD and decision record in the front matter, and the engineering sections linked in the task.
3. [AGENTS.md](../../../AGENTS.md): the non-negotiable rules.

### 2. Ask where the scope ends

1. Write a short **in scope / out of scope** list from the task's What and the PRD. Put neighbouring work that belongs to other tasks under "out of scope", with their IDs.
2. Ask the user to confirm where the scope ends. Record the question and the answer as an Open questions row (for example "Scope: does this task include `refresh: true`?").
3. If the user widens the scope beyond one problem, split the extra part into a new task with [`create-task`](../create-task/SKILL.md).

### 3. Check the rules

1. List every PRD requirement and decision rule the task touches.
2. Make sure How follows each one, and link it in the step.
3. If two docs disagree, or no rule covers the case, add an open question. Don't pick a side.

### 4. List edge cases

Go through this list and keep the cases that apply:

| Area | Cases |
|---|---|
| CMS responses | Empty page or list; "does not exist" page (HTTP 200); layout changed; session expired; 401; CMS down or slow |
| Limits | Per-user rate limit; global cap; kill switch on |
| Data | Arabic or mixed text; very long content; tables; previous seasons; duplicate names |
| Output | Chunking and the "next" pointer; first and last chunk; nothing found |
| Users | Two users at once; a file the user may not access; isolation of per-user data |
| Files and jobs | Unsupported type; corrupt file; timeout; job still running; worker restart |

For each kept case, either add an acceptance criterion that tests it, or add an open question if the expected behaviour isn't decided.

### 5. Refine How and the acceptance criteria

1. Make each How step concrete:
   - the module, from the [planned code layout](../../../docs/engineering/architecture.md#planned-code-layout);
   - the migration, if any ([data-model](../../../docs/engineering/data-model.md));
   - the tests to write;
   - the skill to use ([`add-cms-parser`](../add-cms-parser/SKILL.md), [`add-mcp-tool`](../add-mcp-tool/SKILL.md), [`live-cms-testing`](../live-cms-testing/SKILL.md)).
2. Add a How step for each doc that must change with the code.
3. Make every acceptance criterion testable and specific. Every kept edge case has one.
4. Keep the sections in order: What, Why, How, Acceptance criteria, Blockers, Open questions.

### 6. Close the questions

1. Ask the user all open questions in one message.
2. Record each answer (Status `Answered`, the answer and the date). Update How and the criteria to match.
3. Set `Ready` in the task and its README line only when nothing is open.
4. Keep the issue in sync ([commands](../../../docs/tasks/README.md#commands)): update its acceptance checklist and open questions from the task (`gh issue edit <N> --repo pierreofficial/mcp-giu --body-file ...`), and set the project `Status` to the task's status (`Blocked` while anything is open, then `Ready`). Read it back.

## Checklist

- [ ] Task, PRDs, decision records and dependencies read
- [ ] Scope end confirmed by the user and recorded
- [ ] Every touched PRD rule and decision followed and linked
- [ ] Edge cases listed; each one has a criterion or a question
- [ ] How concrete; docs to update listed
- [ ] No assumptions; all questions answered and recorded
- [ ] Status and README line updated
- [ ] Issue checklist and open questions updated; project `Status` matches the task
