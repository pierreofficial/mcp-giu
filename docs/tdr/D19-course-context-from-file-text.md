---
id: D19
title: Course context comes from the shared file text at question time
status: Accepted
date: 2026-12-28
deciders: pierreofficial
related_prds: [P10, P11]
supersedes: null
superseded_by: null
---

# D19: Course context comes from the shared file text at question time

## Context

Students ask "what do I need in the final to get 80%?". The AI needs the course's grade weights for that. The portal and the CMS pages don't have them. They are on a page of a course file, usually the first lecture or the course outline, and every instructor writes them differently: plain lines, a table, a scan, "best 2 of 3 quizzes".

The text of those files is already stored and shared under the access rule of [D06](D06-shared-file-cache-access-rule.md), and opening a course loads its files ([T163](../tasks/T163-load-course-on-open.md)).

A read-only check on production (2026-12-28) searched the first 30 pages of each current course's files for pages that name a midterm and a final and have at least 3 percentages. It found the weights of 13 of 14 courses on 19 pages, with no wrong page, in 5 ms at p50 and 65 ms at p99.

## Decision

We find the pages that hold a course's context when the student asks, in the stored file text, and give the AI the page's own words with their source. We store no derived copy and no parsed numbers.

- **The rule only picks pages.** Reading the weights is the AI's job, on the original text. A page picked by mistake costs a little text, not a wrong number in our data.
- **Access** is D06's rule, in the query itself. The files are the ones linked on the student's own course page now, so a removed or replaced file is never used, and a file linked from another course is.
- **Not read yet is not "none".** The files' states are read before the pages, and the reply names what isn't read.
- **Delivery** is `outline(course, task="grades")`: the rules, the pages and the next calls, without the file list. No new tool.
- **Nothing the student types is stored or shared,** and their grades stay in the existing per-user cache.
- **No university rules.** Letter grades, GPA, pass marks and absence limits aren't in the course files. The AI says that it doesn't have them.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Find the pages at question time and return their text | Always matches the files; nothing to rebuild; the source is on the page | A page that writes its weights without percentages is missed | Chosen |
| B: A stored card per course | One fast read | Goes stale when a file changes, and needs a table, a job and rebuild logic for a query that takes milliseconds | Rejected |
| C: A language model on our side extracts the weights | Handles any layout | Costs money per file, and one mistake reaches every student of the course | Rejected |
| D: Students enter the weights | Works without files | One wrong entry reaches everyone, and it shares what a student typed | Rejected; the AI asks the student and uses the answer in that chat only |

## Consequences

- **Positive:** no migration, no job, no new personal data. A new upload counts as soon as it is read.
- **Negative / trade-offs:** the rule misses weights drawn as a chart, or written as 0.2 instead of 20%. The reply then gives a `search` call and tells the AI to ask the student.
- **Follow-up work:** university regulations, as one reviewed text per university, when the owner has the document.

We would look at this again if the rule missed many courses in a new season, or if other context (attendance rules, office hours) couldn't be found by a rule on one page.

## Evidence

The production check above, and the sizes and times in [T170](../tasks/T170-grade-context.md#results).

## Open points

Charts with fractions (one course of 14). Numbers like 0.2 are also what the axes of ordinary plots show, so supporting them needs a check for wrong pages on real courses first.

## Related

- PRDs: [P10](../prd/P10-file-reading-quality.md) (R17), [P11](../prd/P11-student-portal.md) (user story 9)
- TDRs: [D06](D06-shared-file-cache-access-rule.md), [D14](D14-compact-complete-file-reading.md)
- Engineering docs: [design system](../engineering/design-system.md#mcp-tool-output-conventions)
