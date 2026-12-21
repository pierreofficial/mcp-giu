---
id: T086
title: outline tool and incomplete-search notice
status: In Review
milestone: M10
related_prds: [P10, P04, P02, P05]
related_decisions: [D14, D06]
depends_on: [T085]
pr: "https://github.com/pierreofficial/mcp-giu/pull/240"
issue: 182
---

# T086: outline tool and incomplete-search notice

**Related:** [P10](../prd/P10-file-reading-quality.md) (R7, R8, R14), [P04](../prd/P04-file-reading.md), [P02](../prd/P02-courses-and-content.md), [P05](../prd/P05-search-and-sync.md) (R5, R6), [D14](../tdr/D14-compact-complete-file-reading.md) (decision 7), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [design-system: search hits](../engineering/design-system.md#search-hits), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests), [testing: reading benchmark](../engineering/testing.md#reading-benchmark)  
**Depends on:** [T085](T085-token-budgeted-chunks.md)

## What

A new `outline` tool lets the assistant plan before reading:

- **For a course:** every file of every type (lectures, labs, tutorials, assignments, sheets, exams), by week. Each shows its state (ready, still being read, not downloaded) and size, plus the `sync` call that downloads the missing ones.
- **For a file of any type:** its pages, slides or sheets with their titles.

`search` also says when some of the course's files are not read yet, so results may be incomplete, instead of a bare "no results".

## Why

To summarise or revise a whole course well, the assistant must know how many files there are, how big they are and which are ready. Today it only finds out by reading ([P10](../prd/P10-file-reading-quality.md) R7, user stories 4 and 5). The `summarize_course` and `exam_prep` prompts ([T087](T087-mcp-prompts.md)) start with it.

A search that says "No results" while half the course's files are unread misleads the assistant (R8).

## How

1. Add `outline` with two modes ([D14](../tdr/D14-compact-complete-file-reading.md) decision 7).
   - **Course mode** (`outline(course, season?)`):
     - reads the course page through the per-user cache, as `get_course` does, which also records file access ([D06](../tdr/D06-shared-file-cache-access-rule.md));
     - lists every file item of the course by week (Q2), each with its `contentId`, CMS item type and file type;
     - gives each file's state from the shared file cache: `ready`, `processing` (with the number of pages still waiting for OCR, [T101](T101-worker-priority-chunked-ocr.md)) or `not downloaded`;
     - for ready files, shows pages, estimated compact tokens and the number of `read_file` calls needed. Files not downloaded show their size in bytes when the course page gives it;
     - never downloads or queues anything (Q1);
     - when some files are not downloaded, ends with the exact copy-ready call `sync(course=…, include_files=true)` ([P05](../prd/P05-search-and-sync.md) R6) and a count of such files;
     - ends with totals by state and by item type, for example `18 files: 11 lectures, 5 labs, 2 sheets. 15 ready, 1 being read, 2 not downloaded.`
   - **File mode** (`contentId`, `url` or `archiveId`, with `course`, `season` and `inner_path` as in `read_file`), for every type:
     - one line per page or slide (PDF, PowerPoint, Word pages), per sheet part (Excel) or per file (text, code, image), with its number and title (Q3);
     - folded build groups as one line ([T084](T084-compact-page-text.md)), and image, OCR, formula and OCR-pending markers;
     - the totals (pages, estimated tokens, calls);
     - a ZIP lists its inner files with their type, size and state.
2. Compute tokens and calls with the same compaction and chunking that `read_file` uses (shared code, so the numbers never disagree).
3. Follow the output conventions: a heading, escaped CMS text, inline IDs and copy-ready `read_file` calls ([design-system](../engineering/design-system.md#mcp-tool-output-conventions)).
4. **Incomplete search.** When `search` has a `course` and some of that course's file items are not `ready` in the shared cache (not downloaded or still being read), add one line next to the coverage line, also when there are hits. For example: `_4 files in this course are not read yet; results may be incomplete. Read them with read_file or run sync(course=…, include_files=true)._` The "No results" message then says the same instead of only suggesting other words.
   - This needs the course's file items, which come from the cached course page. If the course page was never opened, the existing "Nothing has been read" line stays.
   - Document it in [P05](../prd/P05-search-and-sync.md) R5 and [design-system: search hits](../engineering/design-system.md#search-hits).
5. Add `outline` to the isolation suite ([T050](T050-isolation-test-suite.md)).
6. Update the tool lists: [README](../../README.md#planned-mcp-tools), [architecture](../engineering/architecture.md#modules-inside-web-unless-noted) (tool count) and [design-system](../engineering/design-system.md#file-reading-quality-planned-m10).
7. Rerun the benchmark ([T083](T083-reading-benchmark.md)) with the outline added. Add the before/after table to the PR and update the recorded results.

## Acceptance criteria

- [x] A course outline for course C lists all 18 files, of every type, by week, with `contentId`, item type, file type and state. Ready files show pages, estimated tokens and calls. No request is sent to the fake CMS beyond the course page, and no job is queued (test).
- [x] With some files not downloaded, the outline names them as `not downloaded` and ends with the exact `sync(course=…, include_files=true)` call; a file still in OCR shows `processing` with its pending pages count (test).
  - Added by [T101](T101-worker-priority-chunked-ocr.md): a file with only OCR left shows `processing (2 pages still waiting for OCR)`, and its file outline lists the readable pages, the pending ones on one line and the `outline` call to run again. Evidence: `test_a_file_with_ocr_pending_is_outlined_in_part` and `test_a_zip_listing_names_its_files_with_ocr_pending`.
- [x] A file outline works for every T083 fixture type (PDF, PowerPoint, Word, Excel, text, image, ZIP and an inner file) and an archive file (`archiveId`). It lists pages, slides, sheet parts or inner files with numbers and titles, build groups as one line, markers and totals (test).
- [x] A file the student may not see returns `not_found`, and the isolation suite covers `outline` (`test_every_registered_tool_has_an_isolation_case` passes).
- [x] The token and call numbers in an outline match what `read_file` then returns for the same file (test).
- [x] `search` with a `course` whose files are partly unread shows "N files in this course are not read yet; results may be incomplete", with hits and with no hits. With every file ready, the line is absent (test).
- [x] Benchmark: a before/after table of the tokens and calls needed to learn every file's size in course C. Before means `get_course` plus the first `read_file` chunk of each file; after means `outline`. Also the outline tokens for each fixture, with the recorded results updated.
- [x] README, architecture, design-system and [P05](../prd/P05-search-and-sync.md) R5 describe `outline` and the search notice.

## Blockers

[T085](T085-token-budgeted-chunks.md).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does a course outline download and extract files not read yet ([D14](../tdr/D14-compact-complete-file-reading.md) Q5)? | Answered | No. It shows each file's state (ready, processing, not downloaded) and size, and suggests the exact `sync(course=…, include_files=true)` call (owner). (2026-12-21) |
| Q2 | Which course items are listed? | Answered | Every file item of every type, with its CMS item type (lecture, lab, tutorial, assignment, sheet, exam, …), so the assistant can choose (owner). Videos are left out because they can't be read ([P04](../prd/P04-file-reading.md)). (2026-12-21) |
| Q3 | Where does a page, slide or sheet title come from? | Answered | The slide title for PowerPoint; the sheet name and row range for Excel; the file name for text, code and images; otherwise the first line left after removing header and footer lines, up to 80 characters (owner). (2026-12-21) |
