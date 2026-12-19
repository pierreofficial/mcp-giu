---
name: create-task
description: Use when the user gives a new requirement that should become a task in docs/tasks/. Reads the architecture and data model, checks whether a database change is needed, checks for a similar existing task (and asks the user what the difference is), then writes a focused task with What, Why and How, testable acceptance criteria and open questions, and adds its line to docs/tasks/README.md. Never puts an assumption in a task.
---

# Create a task

A task is one focused problem, written so that anyone can implement it without guessing. Tasks live in [`docs/tasks/`](../../../docs/tasks/), one file each, with one line per task in [`docs/tasks/README.md`](../../../docs/tasks/README.md).

**Input:** the user's requirement, quoted as they gave it. If there is no clear requirement, ask for one before doing anything else.

## Rules

- **Never put an assumption in a task.** An assumption is any value, limit, name, tool, format or behaviour that neither the docs nor the user decided. Write it as an open question instead.
  - Wrong: "Use a limit of 50 messages."
  - Right: "Use the default limit decided in Q1", with Q1 = "What is the default `limit`?"
- **Every question goes under Open questions** and is asked to the user. **Every answer is recorded** in the same row.
- **A task with any open question or blocker is `Blocked`.** It becomes `Ready` only when every question is answered and no blocker remains.
- **One problem per task.** Split it if it grows (see step 6).
- **IDs are sequential:** `T001`, `T002`, ... Take the highest existing ID plus one. Never reuse an ID.
- Don't change the product scope. If the requirement isn't covered by an Approved PRD, ask the user first. If they confirm it, update or add the PRD with [`write-prd-tdr`](../write-prd-tdr/SKILL.md) before writing the task.
- No personal data, real CMS HTML or credentials in a task ([AGENTS.md](../../../AGENTS.md)).

## Steps

### 1. Understand the requirement

1. Restate the requirement in one sentence. If two readings are possible, ask which one is meant.
2. Find the PRD requirement(s) and decision records it touches: [docs index](../../../docs/README.md), [PRDs](../../../docs/prd/), [decision records](../../../docs/tdr/), and the [roadmap](../../../docs/engineering/roadmap.md) for the milestone.

### 2. Look for a similar task

1. Read [`docs/tasks/README.md`](../../../docs/tasks/README.md) and search the task files for the same tool, table, page or feature:
   ```powershell
   Select-String -Path docs\tasks\T*.md -Pattern '<keyword>' | Select-Object Path, LineNumber
   ```
2. If a task already covers the same or a similar problem (any status, including `Done`), **stop and ask the user what the difference is** before planning. Record the question and their answer in the new task's Open questions. If there is no difference, don't create a duplicate; point to the existing task.

### 3. Read the architecture

1. Read [architecture](../../../docs/engineering/architecture.md): which component (`web`, `worker`, Postgres, the CMS client) and which module from the [planned code layout](../../../docs/engineering/architecture.md#planned-code-layout) the work belongs to.
2. Check the boundaries in [AGENTS.md](../../../AGENTS.md): read-only allow-list, no 401 retries, only `web` talks to the CMS, per-user isolation, no background polling.
3. If the requirement touches the CMS, read [cms-reference](../../../docs/engineering/cms-reference.md). Unknown markup or protocol is a **discovery step** in How (done with [`live-cms-testing`](../live-cms-testing/SKILL.md)), not a guess.

### 4. Check the database

1. Read [data-model](../../../docs/engineering/data-model.md).
2. Decide whether the task needs a new table, a new column, an index or a data migration.
3. If code exists, also check the current schema: read the migrations and compare them with data-model. If they differ, record the drift as an open question.
4. If a schema change is needed:
   - add a How step "Add a migration for `<table>` as in data-model";
   - if data-model doesn't describe it yet, add a How step to update data-model, and ask the user about any column or retention rule the docs don't decide.

### 5. Write the task

1. Copy [`docs/tasks/_template.md`](../../../docs/tasks/_template.md) to `docs/tasks/TXXX-short-kebab-slug.md`.
2. Fill the front matter: `id`, `title`, `status`, `milestone`, `related_prds`, `related_decisions`, `depends_on`, `pr: ""`.
3. Write the sections **in this order**, with What, Why and How in sequence:
   - **What:** the problem and the observable result, in one paragraph.
   - **Why:** the PRD requirement, decision or milestone it serves, with links.
   - **How:** ordered steps. Each one follows a doc or a recorded answer. Refer to open questions as "as decided in Qn".
   - **Acceptance criteria:** checkboxes, each testable by a test, a command or an observable result.
   - **Blockers:** external things the team can't settle alone (for example the hosting provider), or "None."
   - **Open questions:** the table `| # | Question | Status | Answer |`, or "None."
4. Set the status: `Blocked` if there is any open question or blocker, otherwise `Ready`.

### 6. Split if it grows

Split the task when any of these is true:
- the What needs "and" to describe two different problems;
- How has more than about 8 steps;
- it touches several unrelated modules (for example a parser and the vault);
- the acceptance criteria test unrelated behaviours.

Make one task per problem, link them with `depends_on`, and give each its own ID.

### 7. Add it to the index

Add exactly one line to the table in [`docs/tasks/README.md`](../../../docs/tasks/README.md), in ID order:

```markdown
| [TXXX](TXXX-short-slug.md) | Title | Blocked | One-line description |
```

### 8. Ask the open questions

1. Ask the user every open question in one message, with the options the docs mention.
2. Record each answer in its row: set Status to `Answered` and put the answer (with the date) in Answer. Don't delete answered rows.
3. Update How and the acceptance criteria to follow each answer.
4. When every question is answered and there are no blockers, set the status to `Ready` in the task and in the README line.

## Checklist

- [ ] Requirement restated, and mapped to an Approved PRD (or the PRD updated first)
- [ ] Similar tasks checked; difference asked and recorded if one exists
- [ ] Architecture read; component and module named
- [ ] Data model checked; migration step added if needed
- [ ] What → Why → How in sequence; acceptance criteria testable
- [ ] No assumptions; every undecided point is an open question
- [ ] Status `Blocked` while anything is open
- [ ] One problem only; split if needed
- [ ] Sequential ID; one line added to `docs/tasks/README.md`
