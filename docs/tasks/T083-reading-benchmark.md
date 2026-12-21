---
id: T083
title: Reading benchmark and coverage test
status: In Review
milestone: M10
related_prds: [P10, P04]
related_decisions: [D14, D07]
depends_on: [T039]
pr: "https://github.com/pierreofficial/mcp-giu/pull/230"
issue: 179
---

# T083: Reading benchmark and coverage test

**Related:** [P10](../prd/P10-file-reading-quality.md) (R1, R2, R14), [P04](../prd/P04-file-reading.md), [D14](../tdr/D14-compact-complete-file-reading.md) (decisions 1 and 2)  
**Engineering:** [testing: reading benchmark](../engineering/testing.md#reading-benchmark), [testing: real-world reading check](../engineering/testing.md#real-world-reading-check), [testing: fixtures](../engineering/testing.md#fixtures), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T039](T039-read-file-tool.md)

## What

A script measures how course files are read today, for every file type:

- tokens, calls, time and coverage per file;
- the same per type;
- the same for a whole course.

It runs on synthetic course files: lecture slides, lab sheets, a Word assignment, an Excel sheet and a ZIP. Its lossless check fails if any line of the stored text is missing from a full read. The baseline results are committed.

The same script can measure a running server, local or hosted, printing numbers only. It runs first, with [T102](T102-concurrency-load-test.md), before any optimisation ([D14](../tdr/D14-compact-complete-file-reading.md) decision 1).

## Why

[P10](../prd/P10-file-reading-quality.md) sets targets: at least 40% fewer tokens on lectures, and 100% coverage everywhere. Without a baseline and a coverage check, [T101](T101-worker-priority-chunked-ocr.md) and [T084](T084-compact-page-text.md) to [T087](T087-mcp-prompts.md) can't show a before/after or prove that nothing was lost. The owner asked to measure before and after every performance change and to get the results (owner, 2026-12-21).

## How

1. Build synthetic fixtures with the generators in `tests/generated_files.py`: no real CMS text, names or files ([testing: fixtures](../engineering/testing.md#fixtures)). Shapes as in Q4.
   - **F1** `lecture_builds.pdf`, 40 pages:
     - the same header (`CSEN 000 – Example Course`) and footer (`Dr. Example · Page n of 40`) on every page;
     - three animation build groups of 3–5 pages each, one of them adding a picture on its last step;
     - two empty pages, a closing "Questions?" page, two pages with a picture and no text;
     - a page of scattered math characters (a formula);
     - an `Example:` line in the body of several pages.
   - **F2** `lecture_builds.pptx`: 30 slides, with build steps as duplicated slides, a footer drawn as a plain text box (not a placeholder), a table and speaker notes on some slides.
   - **F3** `lecture_scanned.pdf`: 8 scanned pages (read by OCR).
   - **F4** `lab_sheet.pdf`: a 6-page lab or tutorial sheet with a course header on every page, numbered exercises, an `Exercise` label on most pages in the body, and code blocks.
   - **F5** `assignment.docx`: about 8 pages of headings, paragraphs, a numbered list and a table.
   - **F6** `grades_sheet.xlsx`: two sheets, one long enough to span several pages, with empty rows and columns, short rows and a few formula cells.
   - **F7** `lab_files.zip`: a PDF, a `.py` file with indentation and a `.txt` file.
   - **Course C:** 18 files on one fake course page: 11 lectures (variants of F1, F2 and F3), 5 labs (variants of F4 and F7) and 2 sheets (F5, F6).

   Every distinct piece of content carries a unique marker word (for example `fact0412`).
2. Add the **lossless check**, used by the benchmark and by tests. For a file, every normalised non-empty line of its stored page text (`file_pages.text`) must appear in the output of a full read. That output is the concatenation of every chunk from page 1 to "End of file".
   - Normalised means whitespace collapsed.
   - The shown-once header block counts as output.
   - A line the [D14](../tdr/D14-compact-complete-file-reading.md) header/footer rule removes is matched with its digits masked, as the rule groups it.
   - Coverage is the share of lines found, reported per file and per type, and marker coverage is reported too.
3. Add the benchmark script where Q1 decides, with two modes.
   - **Fixture mode:** runs the dev server in-process on `FakeCms` and the test Postgres, with worker jobs run inline (as `tests/file_reading.py` does). For each file, a simulated reader calls `read_file` and follows each footer's copy-ready next call until "End of file". It records per file:
     - type and pages;
     - calls to reach "End of file";
     - tokens of each call, the first call and the total;
     - coverage after the first call and at the end (lines and markers);
     - time per call.

     It prints totals per type, and for course C the total tokens and calls to read every file fully.
   - **Server mode:** connects as an MCP client to a running server, local (`mcp-giu stdio` with the developer's own account from the git-ignored `.env`) or hosted (the production URL, [T064](T064-staging-deployment.md)), logged in as Q3 decides. It reads the files named on the command line (`course` and `contentId`s) the same way:
     - it records per file the pages read and total pages, calls, tokens and time;
     - it runs each file twice and reports both, so a cold cache (first download and extraction) and a warm one are visible;
     - it prints numbers only, with files named by position (`file 1`, `file 2`) unless the operator gives labels;
     - it never prints or stores file text, titles, course names or credentials, and writes nothing to the repository.
4. Count tokens as Q2 decides: characters ÷ 4 (the server's estimate) and a real tokenizer, side by side.
5. Commit the baseline results where Q1 decides: one row per fixture, totals per type and for course C, with the code commit, date and machine (time depends on the machine). The script regenerates the file with a `--write` flag, and each later task's PR updates it.
6. Add a test that runs fixture mode on every fixture and fails below 100% final coverage, with no time thresholds, so every later PR is checked in CI.
7. Fill in [testing: reading benchmark](../engineering/testing.md#reading-benchmark) with the real commands. The owner runs the [real-world reading check](../engineering/testing.md#real-world-reading-check) once on this baseline and keeps the record outside the repository.

## Acceptance criteria

- [x] F1–F7 and course C are synthetic, generated at test time or committed small; no real CMS text, names or files (review).
- [x] Fixture mode prints per fixture: type, pages, calls to "End of file", tokens per call, first-call tokens and total tokens (both counts), first-call and final coverage (lines and markers), and time. It also prints totals per type and for course C (command run, output in the PR).
- [x] The lossless check fails when one line of a page is dropped from the output, and passes when only whitespace changes (test).
- [x] Final coverage is 100% for every fixture on the current code, and the test fails any later change below 100% (test).
- [x] The baseline results are committed where Q1 decides, with commit, date and machine (file in the PR).
- [x] Server mode measures both a local dev server and a hosted server URL. It reports cold and warm runs separately and prints numbers only. A test on the in-process server checks that its output contains no fixture text, title or credential.
- [x] [testing](../engineering/testing.md#reading-benchmark) documents both modes.
- [x] With [T102](T102-concurrency-load-test.md), the baseline is run on current `main` and reported to the owner before any optimisation PR (see T102).
- [x] CI stays green with the new test.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Where do the script and the committed results live? | Answered | Script `tests/benchmark/reading.py` (run with `uv run python tests/benchmark/reading.py`, not collected by pytest); results `docs/engineering/reading-benchmark.md` (a Markdown table regenerated by `--write`), shared with [T102](T102-concurrency-load-test.md) (owner). (2026-12-21) |
| Q2 | How are tokens counted? | Answered | Characters ÷ 4 (the server's estimate) and a real tokenizer (for example `tiktoken` `o200k_base` as a dev-only dependency), reported side by side ([D14](../tdr/D14-compact-complete-file-reading.md) Q3). (2026-12-21) |
| Q3 | How does server mode log in to a hosted server? | Answered | The MCP SDK client's OAuth flow, which opens the login page in a browser. The token is kept in memory only, never printed or saved (owner). (2026-12-21) |
| Q4 | Are the fixture shapes in How step 1 right (F1–F7 and an 18-file course)? | Answered | Yes. The fixtures cover lecture slides, a lab-sheet PDF, a Word assignment, an Excel sheet and a ZIP besides lectures, and results are reported per type (owner). (2026-12-21) |
