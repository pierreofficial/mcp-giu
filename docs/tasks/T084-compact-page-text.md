---
id: T084
title: Compact, lossless page text
status: In Review
milestone: M10
related_prds: [P10, P04, P09]
related_decisions: [D14, D13, D12]
depends_on: [T083, T102]
pr: "https://github.com/pierreofficial/mcp-giu/pull/229"
issue: 180
---

# T084: Compact, lossless page text

**Related:** [P10](../prd/P10-file-reading-quality.md) (R2, R3, R4, R14), [P04](../prd/P04-file-reading.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decisions 2–4), [D13](../tdr/D13-student-archive-import.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [design-system: pages and slides](../engineering/design-system.md#pages-and-slides), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [testing: reading benchmark](../engineering/testing.md#reading-benchmark)  
**Depends on:** [T083](T083-reading-benchmark.md) and [T102](T102-concurrency-load-test.md) (the baseline report)

## What

`read_file` returns compact text for every file type, at read time. It drops only true noise:

- headers and footers repeated in the same place on most pages;
- animation build steps;
- empty and closing pages;
- spreadsheet headings repeated per page, and trailing empty cells;
- extra whitespace.

Nothing else is removed. The coverage test proves that every line of the stored text is still in the output, and page numbers stay correct. What the worker stores doesn't change, so files already in the production cache benefit at once. This is the first PR of the stack T084 → [T085](T085-token-budgeted-chunks.md) → [T086](T086-outline-tool.md) → [T087](T087-mcp-prompts.md).

## Why

Build steps, repeated headers and footers, empty slides and repeated spreadsheet headings make up a large part of a file's tokens ([P10](../prd/P10-file-reading-quality.md) R3). The goal is zero content loss, so each rule is narrow and tested (R2). [D14](../tdr/D14-compact-complete-file-reading.md) compacts at read time so the text fingerprint ([D13](../tdr/D13-student-archive-import.md) duplicate hiding) and the search index stay as they are (R4).

## How

1. Add a compaction step for `read_file` reads of more than one page. It works on the stored page text of the whole file (or ZIP inner file, or archive file), per type ([D14](../tdr/D14-compact-complete-file-reading.md) decision 3):

   | Type | Rules applied |
   |---|---|
   | PDF | Header/footer, build steps, empty and closing pages, formula marker, whitespace |
   | PowerPoint | Header/footer, build steps, empty and closing pages, whitespace. Speaker notes and tables are kept as they are |
   | Word | Empty pages, whitespace. Body text is never removed. Word headers and footers aren't extracted today (`extract/docx.py`); the header/footer rule applies only if a later change extracts them |
   | Excel | Excel tables (below), whitespace |
   | Text and code | Trailing spaces and runs of more than one blank line only; indentation and every other character kept |
   | Images | Unchanged |

2. **Header/footer rule** (Q1):
   - A line is removed from a page only when all of these hold:
     - it is among the first 2 or last 2 non-empty lines of that page;
     - the same line (whitespace collapsed and digits masked, so `Page 5 of 60` matches `Page 6 of 60`) is in that position on at least 60% of the file's pages;
     - it is in that position on at least 3 pages.
   - The removed lines are shown once under the file heading of each chunk, as Q3 decides. A line in any other position is never removed, however often it repeats (for example `Example:` or `Exercise 3`).
3. **Build steps:** consecutive pages are folded into the last when **both** hold:
   - every line of each page is also on the next page;
   - no folded page has an image the shown page lacks: `has_images` set on a folded page but not on the shown one, or an `[Image text, …]` block not on the shown page.

   Otherwise the pages are not folded. A folded group is shown as `### Pages 5–8 (build steps, fullest shown)` (`Slides` for PowerPoint), and the `view_page` note names the shown page. A group that crosses a chunk's end is folded within each chunk. Changed by [T149](T149-fast-page-images.md): an earlier page with something to see is never folded, whatever the last page has.
4. **Empty and closing pages:**
   - Pages with no text left and no images are listed on one line, for example `_Pages 12, 30: no text._`.
   - A page whose only text is a closing phrase from Q1 is treated as empty.
   - Pages with images but no text keep their heading and `view_page` note.
5. **Formula marker (PDF):** a page whose extracted text looks like broken math gets one line under its heading, ``_Formula — use `view_page(…)` for the exact form._``, with the copy-ready call. Its text is kept. The detection uses the thresholds in Q5.
6. **Excel tables:**
   - Consecutive pages of the same sheet in a chunk are joined: the `# Sheet: <name> (continued)` heading and the repeated header row are dropped, so the heading and header row appear once per chunk.
   - Trailing empty cells of a row are dropped.
   - Every non-empty cell is kept. Values are shown as stored (Q4).
7. **Single pages and stored data:**
   - A read of exactly one page or slide returns that page's own full text, uncompacted, so search hits ([T044](T044-search-tool.md)) and citations work for folded pages.
   - OCR'd pages and `[Image text, …]` blocks follow their file's rules.
8. **Already-deployed caches:** don't change the worker, `file_pages.text`, `files.text_sha256` or `file_pages.tsv`. If the implementation finds it must change what is stored, follow [D14](../tdr/D14-compact-complete-file-reading.md) decision 4 instead:
   - add an extraction version to `files`;
   - re-extract older files from the kept original, with no CMS request ([D12](../tdr/D12-keep-originals-render-on-demand.md));
   - recompute `text_sha256` and `tsv` in the same transaction;
   - test the upgrade.
9. Measure compaction time on a 200-page file; cache only as Q2 decides.
10. Rerun the benchmark ([T083](T083-reading-benchmark.md)) and the load test ([T102](T102-concurrency-load-test.md)). Add the before/after tables to the PR, per type, and update the recorded results.
11. Document the compact output in [design-system](../engineering/design-system.md#pages-and-slides), moving it out of "planned".

## Acceptance criteria

- [x] **Lossless:** for every T083 fixture (F1–F7 and course C), every normalised non-empty line of the stored text appears in the compact output of a full read, including the shown-once header block. Coverage is 100% per type, and the test fails below 100% (test). _T083's `tests/integration/test_reading_benchmark.py` passes on this branch: 100% line and marker coverage on all 25 fixtures ([results](../engineering/reading-benchmark.md#compact-page-text-t084-before-and-after))._
- [x] Header/footer: a line in the first or last 2 lines on at least 60% of pages and at least 3 pages is removed and shown once. A line repeated in the body (`Example:`, `Exercise`) stays on every page. A line on 2 pages, or on under 60%, stays (tests on F1, F2, F4). _Done for F1 and F2 (`tests/integration/test_compact_fixtures.py`: `Example:` kept on every page) and in `tests/unit/test_compact.py`. In F4, `Exercise N` is line 2 of every page, so Q1's position rule removes it and shows it once as `… · Exercise #`. That's lossless (the checker passes), but not "stays on every page". The owner kept Q1's rule and this behaviour (2026-12-21)._
- [x] Build steps in F1 and F2 are folded into the fullest page, with the page range in the heading. A build group whose earlier step has an image the last one lacks is not folded (test).
- [x] Empty and closing pages appear on one line; a page with images but no text keeps its heading and `view_page` note (test).
- [x] The F1 formula page gets the formula marker and keeps its text; no page of F2–F7 gets one (test). _The token count is over the whole stored page, headers included (Q5: "a page has ≥ 20 tokens"). Without the headers, F1's formula page has only 11 tokens._
- [x] Excel: F6's heading and header row appear once per chunk, fully empty rows and columns and trailing empty cells don't appear, and every non-empty cell does (test).
- [x] Word body text and text/code content are unchanged apart from whitespace; code indentation is byte-for-byte the same (test).
- [x] ZIP inner files (F7) and archive files follow their own type's rules (test).
- [x] Reading a single page returns its full own text, including a page folded into a build group. A `search` hit's open call returns the page with the matching text (test).
- [x] **Already-deployed caches:** a file whose pages were stored before this change reads compactly with no extraction or OCR job queued, and its `text_sha256` and `tsv` are unchanged (test). The archive duplicate-hiding ([T080](T080-archive-duplicate-hiding.md)) and search tests pass unchanged.
- [x] Either the PR states that no stored data changed, or files have an extraction version, and a test shows a file stored by the old version is re-extracted from its kept original with no CMS request, with `text_sha256` and `tsv` recomputed and duplicate hiding and search still correct.
- [x] Benchmark: reading F1 and F2 fully takes at least 40% fewer tokens than the baseline, and every other type takes no more. The PR has the before/after tables from T083 and T102, and the recorded results are updated. _F1 is −41.6% (−43.1% tiktoken). F2 is −26.6% (−30.4%): **owner accepted F2 below 40%, lossless constraint** (2026-12-21); about −36% is expected after T085. No type takes more tokens. The T083 before/after and T102 load-test before/after tables (no regression) are in [reading-benchmark](../engineering/reading-benchmark.md#compact-page-text-t084-before-and-after) and the PR._
- [x] Compaction time for a 200-page file is in the PR (Q2).
- [x] [design-system](../engineering/design-system.md#pages-and-slides) describes the compact output for every type.

## Blockers

The baseline report ([T102](T102-concurrency-load-test.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Repeated-line rule and closing-phrase list ([D14](../tdr/D14-compact-complete-file-reading.md) Q1)? | Answered | Only lines among the first or last 2 lines of a page, on at least 60% of pages and at least 3 pages, whitespace collapsed and digits masked. Closing phrases: "Questions?", "Any questions?", "Thank you", "Thanks", case and punctuation ignored (owner). (2026-12-21) |
| Q2 | Cache the compacted file ([D14](../tdr/D14-compact-complete-file-reading.md) Q4)? | Answered | No cache unless compaction takes more than 50 ms for a 200-page file (owner). (2026-12-21) |
| Q3 | Where are removed header and footer lines shown? | Answered | Once under the file heading of each chunk, as `_On every page (shown once): CSEN 000 – Example Course · Dr. Example · Page n of 60_`, with masked digits shown as `n` (owner). (2026-12-21) **Implemented as** `_On every page (shown once, # = page number):_ CSEN 000 – Example Course · Dr. Example · Page # of 60`: the placeholder is `#` and the lines follow the label unescaped, so T083's lossless checker, which masks digits as `#`, matches them. |
| Q4 | Excel formulas: show the value, and the formula if cheap? | Answered | The value only, as stored today. Extraction reads cached values (`data_only`), so formula text would need a second load of the workbook and a change to stored text. That means an extraction version, a new fingerprint and re-extraction ([D14](../tdr/D14-compact-complete-file-reading.md) decision 4), so it is not cheap. A cell whose formula was never calculated reads empty, as today (owner). (2026-12-21) |
| Q5 | Formula marker thresholds? | Answered | Mark a PDF page when it has at least 20 non-space tokens and at least 30% of them are single characters or math symbols (`= + − × ÷ ^ _ ∑ ∫ √ ≤ ≥ ± ∂ ∞` and Greek letters). Check that F1's formula page is marked and no other fixture page is (owner). (2026-12-21) |
