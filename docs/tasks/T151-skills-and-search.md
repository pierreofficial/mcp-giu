---
id: T151
title: Stronger study skills and search that finds the right page
status: In Review
milestone: M10
related_prds: [P05, P10]
related_decisions: [D05, D14]
depends_on: [T148, T149]
pr: "https://github.com/pierreofficial/mcp-giu/pull/381"
issue: 379
---

# T151: Stronger study skills and search that finds the right page

**Related:** [P05](../prd/P05-search-and-sync.md) (R3), [P10](../prd/P10-file-reading-quality.md) (R16), [D05](../tdr/D05-postgres-storage-and-search.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Engineering:** [data-model](../engineering/data-model.md), [design-system: search hits](../engineering/design-system.md#search-hits), [testing](../engineering/testing.md)  
**Depends on:** [T148](T148-study-skills.md), [T149](T149-fast-page-images.md)

## What

The study skills ask for the drawings of a lecture in words the AI follows, and fit what each app can show. `search` still puts exact matches first, and when there are few it also finds other forms of the words and pages with only some of them.

## Why

Owner request (2026-12-27): connecting the content to the AI is this product's main job, so make it the strongest part, and strengthen the skills.

- **Skills:** T148 compared 6 requests and found no gain in accuracy, so nobody knew whether the skills help.
- **Search:** it needed every word, exactly as written. One word missing from a page ("trees" for "tree") hid that page.

## How

1. **Measure first.** Scoring rules were written before the first run. Fresh AI agents answered the same requests on the same files with and without the rules, and other agents marked the answers without knowing the side.
2. **Skills** (`skills.py`): summary and revision now ask what every important drawing shows and proves; practice spreads its questions over all topics; the question skill is shorter and says how to write a search. The shared rule on drawings has one version per app behaviour (`DRAWINGS`): attached images, one `view_page` call (ChatGPT), or no images (Gemini's app).
3. **Search** (`store/search.py`): the query runs as written first. With fewer than 10 hits, and no quotes, `or` or `-word` in it, a looser query (`_relaxed`) adds texts with all the words in any form, then texts with some of them. The English stem of each word is used as a prefix on the existing index, so there is no migration, extension or bigger index.
4. **The reply says which hits are looser**, so the AI checks them before it cites them.
5. **A test set stays in the repo:** `tests/benchmark/search_quality.py` and `search_questions.json`, with 84 questions about 18 public PDFs. Only names, sources, short hashes and page numbers are committed, not the PDFs.

## Acceptance criteria

- [x] All five skills are compared with and without the rules, with fixed scoring rules and blind marking; runs and spread are reported. Evidence: [Skills](#skills).
- [x] The text changed where the comparison showed a weakness and was measured again; each skill stays within 300 tokens, in one place. Evidence: [Skills](#skills); `test_skills.py` checks the size of each.
- [x] The skills fit what each app does with images. Evidence: `test_skills.py::test_the_rule_on_drawings_fits_what_the_app_shows`, `test_outline_tool.py::test_the_rules_fit_the_students_app`.
- [x] A test set of 84 questions in three languages measures the engine alone and the whole path. Evidence: [Search](#search).
- [x] The right page is found more often, exact-word questions are unchanged, and time and index size are reported. Evidence: [Search](#search), `test_search_index.py::test_a_few_exact_hits_are_followed_by_other_forms_then_by_some_words`, `::test_a_query_that_says_exactly_what_to_find_stays_exact`.
- [x] A student finds only what they may read, also with looser matches, and group-chat messages are never indexed. Evidence: `test_search_index.py::test_looser_hits_follow_the_access_rule`; the existing group-chat tests in `test_search_index.py` and `test_search_indexing.py` pass, and nothing in the indexing changed.

## Blockers

None.

## Results

Measured on 2026-12-27 on the owner's PC. "Shown" means that the 95 % interval of the difference, paired by request, leaves out 0.

### Skills

**How.** 11 requests (English, Arabic, Franco) cover the five skills on five public lecture files. Each ran twice per side: no rules, T148's rules, the new rules. That gives 66 answers for Claude's image behaviour, all marked together. The ranges in brackets are the lowest and highest single answer.

| Measure | No rules | T148's rules | New rules | New against none | New against T148 |
|---|---|---|---|---|---|
| Important drawings explained | 71 % (14-100) | 79 % (21-100) | **98 % (86-100)** | **+27 points, shown** | **+19 points, shown** |
| Topics covered | 94 % (53-100) | 96 % (59-100) | 98 % (75-100) | +3, shown | +2, shown |
| Page citations correct | 98 % (75-100) | 100 % (95-100) | 100 % (95-100) | not shown | not shown |
| Invented or wrong statements per answer | 0.18 (0-1) | 0.18 (0-2) | 0.14 (0-1) | not shown | not shown |
| Says what wasn't read | 100 % | 100 % | 100 % | none | none |
| Clarity, 1 to 5 | 4.45 (3-5) | 4.18 (4-5) | 4.50 (4-5) | not shown | +0.32, shown |
| Tool calls | 9.5 (4-25) | 8.9 (3-24) | 10.0 (4-28) | not shown | +1.1, shown |
| Length, characters | 6,680 | 7,311 | 8,072 (1,291-22,636) | not shown | +761, shown |

- **Where the gain is:** summary and revision, the two skills that never mentioned drawings. One summary request went from 14-21 % of the drawings to 86 %.
- **ChatGPT's behaviour, simulated** (4 requests, 8 answers a side): drawings 95 % with the new rules and 52 % without (shown), topics 100 % and 97 % (shown). The answers are longer: 11,875 characters against 7,140.
- **Gemini's behaviour, simulated** (2 answers a side, too few to conclude): with the rules the AI made no `view_page` call; without them it made one that couldn't work.
- **New files, as a check:** the requests above are the ones that showed the weakness, so three more (explain in English, summary in Arabic, revision in Franco) ran on files no run had used, twice per side (6 answers a side):

  | Measure | No rules | T148's rules | New rules |
  |---|---|---|---|
  | Important drawings explained | 60 % (44-88) | 79 % (31-100) | **97 % (81-100)** |
  | Topics covered | 91 % (90-94) | 97 % (91-100) | 98 % (94-100) |
  | Points without a page, per answer | 0.8 (0-2) | 0 | 0 |
  | Invented or wrong statements per answer | 0 | 0.17 (0-1) | 0 |
  | Clarity, 1 to 5 | 4.3 (4-5) | 4.3 (4-5) | 4.3 (4-5) |
  | Tool calls | 6.3 (4-8) | 6.7 (4-11) | 6.3 (4-8) |

  Against no rules, the gain in drawings (+37 points) and topics (+7) is shown. Against T148's rules it points the same way (+18 points of drawings) but isn't shown: three requests are few.

**What didn't help**

- The question skill: answers were as good without it. It is kept, shorter, because it limits the reading.
- No skill changed the citations, the invented statements or the honesty in a way this test can show: they were already good.
- T148's rules alone helped less: +8 points of drawings on the 11 requests and +19 on the new files, against +27 and +37 with the new rules.

**Limits**

- The agents were Claude models in a coding tool (Claude Opus 5.5 where they named a version; most didn't know theirs). This doesn't prove the same behaviour in the ChatGPT, Claude or Gemini apps, whose image behaviour was only simulated.
- The markers were models of the same kind. They count drawings, and the new text asks for them, so part of the gain is expected.
- The new-rules side also used the new `search`, so differences on the question skill can't be credited to its text.
- The files are well-known public lectures that a model may know already.
- The rules sent with a request grew by up to about 100 tokens (to at most 380), because the shared part grew. Each skill's own text is within 300.
- After the measurement, one shared rule changed because T149's `read_file` stopped waiting for pages without pictures: the AI follows up on "not checked for drawings yet" only where the text refers to a figure it doesn't have, instead of reading the whole part again. That note appeared in none of the measured runs, so neither version of the rule is tested.

### Search

84 questions: 54 English, 16 Arabic, 14 Franco. Each has a fixed query of one kind: exact words, other forms, synonyms, abbreviations, several words, mixed languages, or all Arabic or Franco. The numbers count the questions with a right page in the first 1 / 3 / 10 results.

**The engine, with the fixed query**

| Questions | n | Before | After |
|---|---|---|---|
| All | 84 | 11 / 14 / 14 | **34 / 53 / 64** |
| Exact words | 14 | 11 / 14 / 14 | 11 / 14 / 14 |
| Other forms | 12 | 0 / 0 / 0 | 7 / 11 / 11 |
| Synonyms | 10 | 0 / 0 / 0 | 2 / 3 / 8 |
| Abbreviations | 8 | 0 / 0 / 0 | 3 / 4 / 8 |
| Several words | 10 | 0 / 0 / 0 | 4 / 10 / 10 |
| Arabic or Franco mixed with English | 15 | 0 / 0 / 0 | 7 / 11 / 13 |
| Only Arabic or Franco | 15 | 0 / 0 / 0 | 0 / 0 / 0 |

Every kind except "exact" uses at least one word that isn't on the page, so its 0 before is partly how the test was made.

**The whole path: an AI reads the question, writes the queries (at most 3) and picks a page**

| | Before | After |
|---|---|---|
| First query, right page in the first 1 / 3 / 10 | 40 / 47 / 49 | **52 / 74 / 82** |
| Best of its queries | 70 / 78 / 83 | 64 / 79 / 84 |
| Searches per question | 1.71 | **1.39** |
| The page it chose was right | 83 of 84 | 84 of 84 |

- **The gain is fewer searches and an earlier hit**, not more correct final pages: the AI got there before too, by trying again. It stops earlier now, so the best of its queries has slightly fewer first places.
- **The engine makes the gain.** T151's new wording of the `search` description shows no gain of its own: the old side's queries on the new engine give 57 / 74 / 81.
- **Arabic and Franco:** the AI translates the question into English terms, so all 30 have the right page in the first 10 with its first query.
- **No clear gap is left**, so semantic search wasn't tested.
- The finder agents ran on the text of the older PDF reader. After T150's tables, the benchmark gives the same numbers before and after, with the fixed query and with the AI's first one.

**Time and size.** The index is the same size. On a copy with 23,160 pages, of which the student may read 7,720, a search takes 61 ms at p50 and 209 ms at p95 (before: 21 and 31 ms), and a 500-character query 306 ms (before: 23 ms). Other work was running on the PC. Production wasn't measured.

**Tried and left out:** a second, stemmed index column (39 / 53 / 62: no more pages in the first 10, and it needs a migration); weighting rare words (37-38 / 55 / 65: within the noise, with much more SQL); counting how many words match, joining ligatures, and other length weights (no gain or worse).

### Skills over MCP (report only)

`io.modelcontextprotocol/skills` lets a server deliver skills to an app. Checked on 2026-12-27:

- **Claude:** supported, in beta, on paid plans ([documentation](https://claude.com/docs/connectors/building/skills)). Anthropic's pages disagree on whether the desktop app has it. It needs the MCP revision of 2026-07-28.
- **ChatGPT:** "partial" in the [client matrix](https://modelcontextprotocol.io/extensions/client-matrix). OpenAI documents skills as part of a plugin package.
- **Gemini's app:** no sign of support found.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Do the new rules help in the real apps too? | Open | Not tested: it needs the owner's accounts. |
| Q2 | Why did ChatGPT say that `outline` has no `task`? | Open | Probably an old tool list kept until the connector is refreshed. Not confirmed. |
