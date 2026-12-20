---
id: T081
title: search_archive tool
status: In Review
milestone: M9
related_prds: [P09, P05]
related_decisions: [D13, D05, D06]
depends_on: [T079, T080, T044, T015, T019]
pr: "https://github.com/pierreofficial/mcp-giu/pull/175"
issue: 82
---

# T081: search_archive tool

**Related:** [P09](../prd/P09-student-archive.md) (R6–R9), [P05](../prd/P05-search-and-sync.md), [D13](../tdr/D13-student-archive-import.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [design-system: student archive hits](../engineering/design-system.md#student-archive-hits), [design-system: chunking](../engineering/design-system.md#chunking), [security: student archive](../engineering/security.md#student-archive)  
**Depends on:** [T079](T079-archive-processing.md), [T080](T080-archive-duplicate-hiding.md), [T044](T044-search-tool.md), [T015](T015-tool-output-helpers.md), [T019](T019-course-argument-resolution.md)

## What

The MCP tool `search_archive(query, course?, kind?)` returns ranked, relevant hits from the student archive. Each hit is labelled "student archive, may be outdated" with its year or semester, and the tool description tells the AI to prefer the CMS.

## Why

Students use the archive mainly for past exams and quizzes, without wasting tokens and without preferring outdated content over the CMS ([P09](../prd/P09-student-archive.md) R6–R8, [D13](../tdr/D13-student-archive-import.md) point 5).

## How

1. Register `search_archive` with the arguments `query`, `course` (optional) and `kind` (optional; the values decided in [T076](T076-archive-manifest.md) Q3).
2. Write the tool description: prefer the CMS; use the archive mainly for past exams and quizzes, or when the CMS has nothing (R8).
3. Search archive page text with full-text search (`simple` configuration, [T043](T043-full-text-index.md)), leaving out hidden duplicates ([T080](T080-archive-duplicate-hiding.md)).
4. Return only the archive content the student may see, as decided in Q1.
5. Match the `course` argument as decided in Q4.
6. Format each hit as in [design-system](../engineering/design-system.md#student-archive-hits): course, kind, year or semester, file and page, snippet, the ID decided in [T082](T082-archive-file-reading.md) Q1, and the label "student archive, may be outdated" (R7).
7. Return the number of hits per page decided in Q2, with the "Next" footer ([T015](T015-tool-output-helpers.md)).
8. Keep `search` ([T044](T044-search-tool.md)) as decided in Q3.
9. Add isolation tests to the suite ([T050](T050-isolation-test-suite.md)) for the visibility rule in Q1.

## Acceptance criteria

- [x] A phrase in a synthetic archive exam is found, with its course, kind, year or semester, page and snippet (test).
- [x] Every hit carries the label "student archive, may be outdated" and its year or semester (test).
- [x] The `kind` filter returns only files of that kind, including the thesis and internship categories (test).
- [x] The tool description tells the AI to prefer the CMS and to use the archive mainly for past exams and quizzes, or when the CMS has nothing (test on the registered description).
- [x] A student only gets hits allowed by Q1 (isolation test).
- [x] Results are paged as decided in Q2, with a copy-ready "Next" footer (test).
- [x] `search` behaves as decided in Q3 (test).

## Blockers

None. The questions it waited for were answered on 2026-12-19.

## Open questions

The owner described the difference from [T044](T044-search-tool.md) on 2026-12-19: `search_archive` is a separate tool that searches only the archive, labels every hit as possibly outdated, and tells the AI to prefer the CMS.

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Do students see the archive for all courses or only their enrolled ones? Suggested: only for courses the student has on the CMS, in any season (from their course list), in the spirit of the access rule ([D06](../tdr/D06-shared-file-cache-access-rule.md)). Thesis and internship material is visible to every connected student. | Answered | Approved as suggested (owner, 2026-12-19): only for courses the student has on the CMS, in any season (from their course list), in the spirit of the access rule ([D06](../tdr/D06-shared-file-cache-access-rule.md)). Thesis and internship material is visible to every connected student. |
| Q2 | How many hits per page? Suggested: 10, like `search` ([P05](../prd/P05-search-and-sync.md) R9). | Answered | Approved as suggested (owner, 2026-12-19): 10, like `search` ([P05](../prd/P05-search-and-sync.md) R9). |
| Q3 | Does `search` also cover the archive? Suggested: no. `search` stays CMS-only, and the archive is reached only through `search_archive`, so archive hits are never mixed with CMS hits. | Answered | Approved as suggested (owner, 2026-12-19): no. `search` stays CMS-only, and the archive is reached only through `search_archive`, so archive hits are never mixed with CMS hits. |
| Q4 | How is the `course` argument matched? Suggested: resolved against the student's courses like other tools ([T019](T019-course-argument-resolution.md)), then matched to the archive's course mapping ([T076](T076-archive-manifest.md) Q1); an ambiguous name returns the candidates. | Answered | Approved as suggested (owner, 2026-12-19): resolved against the student's courses like other tools ([T019](T019-course-argument-resolution.md)), then matched to the archive's course mapping ([T076](T076-archive-manifest.md) Q1); an ambiguous name returns the candidates. |
