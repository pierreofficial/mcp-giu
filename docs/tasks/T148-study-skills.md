---
id: T148
title: A library of study skills
status: In Review
milestone: M10
related_prds: [P10]
related_decisions: [D14]
depends_on: [T147]
pr: "https://github.com/pierreofficial/mcp-giu/pull/363"
issue: 362
---

# T148: A library of study skills

**Related:** [P10](../prd/P10-file-reading-quality.md) (R10, R16), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 8)  
**Engineering:** [operations: study skills switch](../engineering/operations.md#study-skills-switch), [design-system](../engineering/design-system.md)  
**Depends on:** [T147](T147-images-per-part.md)

## What

Five short sets of rules, each on using GIU MCP's tools for one kind of request: explain one file, summary, a specific question, whole-course revision and practice questions. The assistant names the one it needs in `outline` and gets it with the course's file list.

## Why

Owner request. Every request got the same guidance, so the rule to read every file before answering applied to a small question as much as to a revision of the course. The study prompts help only students who pick them from a menu.

## How

1. **One file for the text** (`skills.py`): `SHARED` holds what every skill has in common and `SKILLS` holds one entry per skill. A new skill is one new entry.
2. **Delivery** (`tools/outline.py`): an optional `task` argument. The reply starts with the shared rules and that skill, then the usual outline. The names and a few words each are in the tool description, and the server instructions ask for a `task`. An unknown `task` gives the plain outline, not an error.
3. **Prompts** (`prompts.py`): `explain_file`, `summarize_course`, `exam_prep` and `quiz_me` use the text of `explain`, `summary`, `revision` and `practice`. The other seven prompts are unchanged.
4. **Completeness:** a skill's own rule replaces the general one. A question never needs the whole course. A revision goes lecture by lecture, shows what is done and left, and stops for "continue".
5. **Switch:** `mcp-giu kill-switch --skills on|off|status` turns the skills off from the next call, without a build. The four prompts then have their earlier steps. The names stay in the tool description and instructions, which are fixed when the server starts, and a `task` is ignored.
6. **No reminder in `read_file`:** it would repeat for every file, and the server instructions already ask for a `task`.

## Acceptance criteria

- [x] `outline` with a `task` returns the shared rules, that skill only and the same file list, with the same CMS requests (`tests/integration/test_outline_tool.py`).
- [x] Without a `task`, or with an unknown one, the reply is the same as before.
- [x] Each skill is at most 300 tokens, and what they share is written once (`tests/unit/test_skills.py`).
- [x] The four prompts end with the same text as the skill (`tests/unit/test_prompts.py`).
- [x] The switch brings back the earlier outline and prompts from the next call (`tests/integration/test_outline_tool.py`, `tests/unit/test_prompts.py`, `tests/unit/test_kill_switch_cli.py`).

## Blockers

None.

## Results

Tokens counted with `o200k_base`: about 156 added to every conversation, and these to an `outline` call with a `task`:

| Skill | Its text | Sent, with the shared rules |
|---|---|---|
| explain | 114 | 247 |
| summary | 111 | 243 |
| question | 159 | 291 |
| revision | 148 | 280 |
| practice | 116 | 248 |

**Comparison:** six requests on an invented course (8 lectures of 14 pages, 2 labs and a midterm), once with T147's text and once with this one. The reader was a strong model on a local server with a fake CMS. Tokens are those of the text in the tool replies, as characters / 4; images aren't counted.

| Request | Without: calls, tokens | With: calls, tokens | What differed |
|---|---|---|---|
| Explain a lecture | 4, 5,220 | 2, 2,887 | Without, it also read another lecture. With, it cited 12 pages, not 4 |
| Summarise two lectures | 3, 4,786 | 3, 5,057 | Nothing important |
| Question in Arabic, answer in a drawing | 3, 993 | 4, 3,258 | With, it read the page before and after, and searched twice |
| Question on a lecture not read yet | 6, 5,556 | 6, 3,865 | Without, it read two more files in full, not one page range |
| Revise the course | 18, 21,304 | 21, 25,012 | Without, one long reply. With, three replies that show what is left, and 91 page citations, not 49 |
| Practice questions | 3, 2,741 | 3, 3,014 | Nothing important |

- **Same accuracy:** the facts, limits and drawings checked were right in both, so this test shows no gain in facts found.
- **The skills were used:** the assistant chose the matching `task` in all six requests.
- **Reading:** less for one lecture and for the question on an unread lecture, more for the other four. The skills don't always save tokens.
- **Clearest difference:** the revision went lecture by lecture and stopped twice for "continue", with the list of files done and left each time. After three replies it had covered all 11 files.
- **Limits:** one run each, one model, and lectures much shorter and more regular than real ones. The runs were told to read the server's text, which a real app may not do as carefully. The effect on students' apps has to be checked in those apps.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Is the wording of the skills right? | Open | The owner reviews `skills.py` before the merge. |
| Q2 | Do Claude, ChatGPT and Gemini choose a `task`, and are the answers better? | Open | To be compared in the real apps after the deploy, with the switch on and off. |
| Q3 | When can the prompts' earlier steps be removed? | Open | Once the owner decides to keep the skills. They are there only for the switch. |
