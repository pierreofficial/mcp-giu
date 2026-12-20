---
id: T085
title: Token-budgeted chunks and a clear progress footer
status: Blocked
milestone: M10
related_prds: [P10, P04]
related_decisions: [D14]
depends_on: [T084]
pr: ""
issue: 181
---

# T085: Token-budgeted chunks and a clear progress footer

**Related:** [P10](../prd/P10-file-reading-quality.md) (R5, R14), [P04](../prd/P04-file-reading.md) (R6), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 5)  
**Engineering:** [design-system: chunking](../engineering/design-system.md#chunking), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [design-system: errors](../engineering/design-system.md#errors), [testing: reading benchmark](../engineering/testing.md#reading-benchmark)  
**Depends on:** [T084](T084-compact-page-text.md)

## What

For every file type, `read_file` fills each call up to about 10,000 tokens of compact text instead of a fixed 20 pages. The footer says how much of the file was read and, until the end, that the file is not finished.

`still_processing` becomes actionable: it tells the assistant to read the ready files first, come back to this one, and never answer as if it had been read.

## Why

- A fixed page count gives tiny chunks for short slides and huge ones for dense pages, Word pages or spreadsheets.
- The current footer (`Showing pages 1–20 of 60. Next: …`) doesn't stop the assistant from treating the first chunk as the whole file.
- In production, `still_processing` ("Try again shortly") left assistants to answer from the files they had, as if the course had been read.

See [P10](../prd/P10-file-reading-quality.md) R5 and [D14](../tdr/D14-compact-complete-file-reading.md).

## How

1. Replace `CHUNK_PAGES` in `tools/files.py` with a budget of about 10,000 tokens, estimated as characters ÷ 4 (Q1, Q2):
   - each chunk ends at a page boundary, never inside a folded build group ([T084](T084-compact-page-text.md)), and holds at least one page;
   - a `pages`/`slides` range larger than the budget is cut at the budget, and a smaller one is returned as asked.
2. Change the `read_file` footer (a `chunk_footer` option, so other tools keep their footers) to:
   - ``Read pages 1–23 of 60 (38%). Not the end of the file. Next: `read_file(…, pages="24-60")` ``
   - on the last chunk, `Read pages 41–60 of 60. End of file: all 60 pages read.`
   - when pages still wait for OCR ([T101](T101-worker-priority-chunked-ocr.md)), the last chunk says `End of file, but pages 7, 9 are still being read: read them again later.` instead.

   The next call asks for the rest of the file, and the server cuts it at the budget.
3. Add the file-size line to the first chunk, as Q3 decides.
4. Make `still_processing` actionable. The message keeps its code and retry call ([design-system: errors](../engineering/design-system.md#errors)) and says, in this order:
   - the file is still being read and has **not** been read;
   - read the other files that are ready first, then call this again (the copy-ready call);
   - don't answer as if this file had been read; if it is still not ready, say which file is missing.
5. Apply the same to every type: PDF, PowerPoint, Word, Excel, text and code, images, ZIP inner files and archive files ([T082](T082-archive-file-reading.md)).
6. Update the `read_file` description. "About 20 pages per call" becomes the budget, and it says to keep reading until "End of file" to cover the whole file.
7. Rerun the benchmark ([T083](T083-reading-benchmark.md)) and the load test ([T102](T102-concurrency-load-test.md)). Add the before/after tables to the PR and update the recorded results.
8. Update [design-system: chunking](../engineering/design-system.md#chunking), [design-system: errors](../engineering/design-system.md#errors), [P04](../prd/P04-file-reading.md) R6 and its "200-page PDF" acceptance criterion.

## Acceptance criteria

- [ ] Every `read_file` chunk is within about 10,000 tokens (characters ÷ 4), except a single page larger than the budget, which is returned alone (test).
- [ ] A chunk never ends inside a build group (test).
- [ ] The footer shows the range, the total, the percentage and "Not the end of the file" with a copy-ready next call. The last chunk says "End of file: all N pages read.", or lists the pages still waiting for OCR (test).
- [ ] A reader following the next calls reads every page exactly once, for every T083 fixture type, a ZIP inner file and an archive file, with 100% coverage (test).
- [ ] A smaller explicit range is returned as asked; a larger one is cut at the budget, and its next call continues from there (test).
- [ ] `still_processing` says the file has not been read, to read the ready files first and come back with the given call, and not to answer as if it had been read (test).
- [ ] The footers of `get_notifications`, `search`, `get_group_chat` and `search_archive` are unchanged (existing tests pass).
- [ ] Benchmark: calls to "End of file" and tokens per call are compared with the baseline and with [T084](T084-compact-page-text.md)'s results, and final coverage is 100%. The PR has the before/after tables, and the recorded results are updated.
- [ ] [design-system](../engineering/design-system.md#chunking), [P04](../prd/P04-file-reading.md) R6 and the `read_file` description describe the budget.

## Blockers

[T084](T084-compact-page-text.md), and the open question below.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Token budget per call ([D14](../tdr/D14-compact-complete-file-reading.md) Q2)? | Answered | About 10,000 tokens (owner). (2026-12-21) |
| Q2 | Token estimate in the server ([D14](../tdr/D14-compact-complete-file-reading.md) Q3)? | Answered | Characters ÷ 4, checked against the tokenizer count of [T083](T083-reading-benchmark.md) (owner). (2026-12-21) |
| Q3 | Does the first chunk start with the file's size? Suggested: yes, one line under the heading: `_60 pages, about 18,000 tokens: about 2 calls to read it all._` | Open | |
