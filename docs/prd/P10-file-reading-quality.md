---
id: P10
title: File reading quality
status: Approved
last_updated: 2026-12-28
owner: pierreofficial
related_tdrs: [D14, D06, D07, D12, D13, D15, D19]
supersedes: null
superseded_by: null
---

# P10: File reading quality

## Problem

Reading course files is the main reason students connect the server: lectures, labs, tutorials, assignments, sheets and past exams, in PDF, PowerPoint, Word, Excel, ZIP, text and code, and images.

Two cases showed the problem:

- **Local test:** the assistant was asked to "summarise all the Machine Learning lectures" (11 files). It took 5–6 minutes, and the answer gave about one line per lecture, about 3 pages in total.
- **Production** (Azure, [D15](../tdr/D15-azure-container-apps-hosting.md)): a "full ML revision" got "still being read" for many files, because one long OCR job held the only worker.

The tools work ([P04](P04-file-reading.md)), but the way they return text makes good answers expensive:

- `read_file` returns a fixed 20 pages per call, whatever their size. The assistant often reads only the first chunk.
- Raw text is bloated: slides repeated as animation build steps, the same header and footer on every page, empty or "Questions?" pages, and spreadsheet headers repeated on every page.
- A file waiting for OCR returns nothing, not even its pages that are already read.
- Nothing tells the assistant how big or how ready a course and its files are before it starts. Nothing tells it to read everything before answering, or how to spread a long answer over several replies.

Hosting gives speed (shared file cache, [D06](../tdr/D06-shared-file-cache-access-rule.md), and an always-on worker) but not complete answers. This PRD covers the tool design that does.

## Users

All students, especially:

- students revising a whole course before an exam;
- students going through one lecture, lab or assignment after class;
- students on a phone, where waiting and long answers cost the most.

## User stories

1. As a student, I ask "Summarise all Machine Learning materials" and get a real section for every file (lectures, labs and sheets), of a length I chose (brief, standard or detailed). It continues over several replies when I say "continue", and ends by saying how many files were read.
2. As a student, I ask "Explain lecture 4" or "Explain lab 3" and the assistant reads the whole file, not only its first pages, and cites page or slide numbers.
3. As a student, I ask about a 60-slide lecture full of animation build steps, a lab sheet with the course header on every page, or a long Excel sheet. The assistant reads it in fewer calls and tokens, and nothing is lost.
4. As a student, I ask "What files are in CSEN 000 and how long are they?" and get a short outline, with what is ready to read, before anything is read in full.
5. As a student, I ask for a full revision while some files are still being read. The assistant reads the ready files first, comes back to the others, and says clearly if one couldn't be read. A scanned file shows its readable pages at once and says which pages are still waiting.
6. As a student, I pick a ready-made study action in my assistant (summarise a course, explain a file, exam prep, quiz me, flashcards, cheat sheet, catch up, study plan, assignment guide, connect topics, what's new). It reads the right materials in the right order. I can ask for the answer in Arabic or English.
7. As a student using an assistant without prompt support (for example ChatGPT), I still get the same reading behaviour, because the server's instructions and tool descriptions say how to read course files.
8. As a student, I ask one small question and get an answer from the right pages, without the assistant reading the whole course first. When I ask to revise the whole course, it works lecture by lecture and shows what is left.

## Requirements

| # | Requirement |
|---|---|
| R1 | A repeatable reading benchmark measures, per file, per file type and per course: tokens returned, calls needed to reach the end of a file, time, and coverage (how much of the file's content the reader actually saw). It uses synthetic fixtures only (no real CMS data in the repository): lecture slides, a lab-sheet PDF, a scanned PDF, a PowerPoint, a Word assignment, an Excel sheet and a ZIP. Its baseline results are committed. It can also measure a running server, local or hosted, without storing what it reads ([T083](../tasks/T083-reading-benchmark.md)) |
| R2 | Reading is lossless: for every file, every non-empty line of the stored text appears in what a full read returns. Coverage below 100% fails the benchmark ([D14](../tdr/D14-compact-complete-file-reading.md)) |
| R3 | `read_file` returns compact text, with a rule for each file type ([D14](../tdr/D14-compact-complete-file-reading.md) decision 3, [T084](../tasks/T084-compact-page-text.md)). It drops only noise: <ul><li>headers and footers repeated in the same place on most pages, shown once instead</li><li>animation build steps, folded into their fullest page</li><li>empty and closing pages, reduced to one line</li><li>spreadsheet headers repeated per page, and empty cells</li><li>extra whitespace</li></ul> Indentation of code is kept. Pages whose text looks like broken math point to `view_page`. Page and slide numbers stay correct and citable |
| R4 | Compaction doesn't change what is stored, fingerprinted or searched. The text fingerprint used to hide archive duplicates ([D13](../tdr/D13-student-archive-import.md)) and the search index stay as they are. Files already in the production cache read compactly, with no re-extraction ([T084](../tasks/T084-compact-page-text.md)). When a later change stores different text, older files are read again in the background from their originals and stay readable meanwhile ([D14](../tdr/D14-compact-complete-file-reading.md) decision 4, [T144](../tasks/T144-complete-file-reading.md)) |
| R5 | `read_file` chunks by a token budget (about 10,000 tokens) instead of a fixed 20 pages. Its footer says how much of the file was read ("pages 1–23 of 60, 38%"), says the file is not finished until the end, and gives the copy-ready next call. A file still being read gets an actionable message: read the ready files first, come back to it, and don't answer as if it had been read ([T085](../tasks/T085-token-budgeted-chunks.md)) |
| R6 | The server offers MCP prompts for common study tasks on any course material, each with an optional `language` (`ar` or `en`): `summarize_course`, `explain_file`, `exam_prep`, `quiz_me`, `whats_new`, `cheat_sheet`, `flashcards`, `catch_up`, `study_plan`, `assignment_guide` and `connect_topics` ([T087](../tasks/T087-mcp-prompts.md)) |
| R7 | An `outline` tool lists every file of a course, of every type. Each file shows its state (ready, still being read, not downloaded) and size (pages, estimated tokens, calls needed), with the `sync` call that downloads what is missing. For any file, it also lists its pages, slides or sheets with their titles. It never downloads, and it follows the same access rule as `read_file` ([D06](../tdr/D06-shared-file-cache-access-rule.md), [T086](../tasks/T086-outline-tool.md)) |
| R8 | `search` says when some of the course's files are not read yet, so results may be incomplete, instead of a bare "no results" ([P05](P05-search-and-sync.md) R5, [T086](../tasks/T086-outline-tool.md)) |
| R9 | `summarize_course` calls `outline` first, then reads every file until "End of file". It writes one section per file with a fixed length budget: about 100 words (brief), 300 (standard) or 800 (detailed) per file. When that doesn't fit in one reply, it splits the answer and tells the student to say "continue" |
| R10 | Completeness rule, in the server instructions and in the prompts that read many files and have no skill (`cheat_sheet`, `flashcards`, `catch_up`). A skill (R16) replaces it with the rule that fits its request: <ul><li>no final answer until every file reached "End of file";</li><li>a file still being read is read again after the others;</li><li>the answer ends with a coverage line counting all files by kind, for example "Read 18/18 files: 11 lectures, 5 labs, 2 sheets";</li><li>any file that couldn't be read is named</li></ul> |
| R11 | `assignment_guide` explains requirements, deadline and related materials, and gives hints only, never a full graded solution (academic integrity) |
| R12 | The server instructions and the tool descriptions carry the same short reading guidance as the prompts, for clients without prompt support: outline first, read to "End of file", the completeness rule, cite pages, use the attached images, and `view_page` only for the listed pages and formulas that matter |
| R13 | The worker stays responsive under load: extraction comes before OCR, and OCR runs in small batches. A file waiting for OCR returns its readable pages at once and lists the pages still waiting ([T101](../tasks/T101-worker-priority-chunked-ocr.md)). A page opened with `view_page` waits for neither, and a new file's first images come before its OCR: a scanned page can be seen before its text is read ([T149](../tasks/T149-fast-page-images.md)) |
| R14 | Measure before and after. The order is fixed: <ul><li>first the reading benchmark (R1) and a concurrency load test: about 20 students at once against a fake CMS, reporting response times, worker queue wait, time until all files are ready, CMS rate-limit queueing, and CPU and memory ([T102](../tasks/T102-concurrency-load-test.md));</li><li>then a baseline report on current `main`, given to the owner before any optimisation;</li><li>then each optimisation PR, with a before/after table from the same runs, updating the recorded results;</li><li>last, a final summary comparing the whole baseline with the end result.</li></ul> The owner also repeats a manual real-world check on their own machine with real CMS data, which never enters the repository ([testing](../engineering/testing.md#real-world-reading-check)) |
| R15 | An explanation doesn't miss a drawing because the assistant didn't open it ([T145](../tasks/T145-lecture-images-with-text.md), [T147](../tasks/T147-images-per-part.md)): <ul><li>`read_file` attaches the images of the important pages of the part it returns, next to their text and labelled with the page number;</li><li>a part ends at the text limit or at 8 images, so reading to "End of file" gives every important image, and the footer says how many are still to come;</li><li>it waits at most a few seconds for an image, and lists every page with a drawing it didn't attach, may hold one or wasn't checked yet, with the `view_page` call;</li><li>it works for every faculty: circuits, plots, scans, photos of specimens, chemistry, plans;</li><li>files already stored get it too, in the background, without CMS requests and behind every student's file;</li><li>an app that doesn't show attached images gets one `view_page` call for them (ChatGPT), or is told which pages it can't see so that it tells the student (Gemini's app) ([T149](../tasks/T149-fast-page-images.md));</li><li>a switch turns it off without a new build</li></ul> |
| R16 | A library of study skills: short rules on using GIU MCP's tools for one kind of request ([T148](../tasks/T148-study-skills.md)). <ul><li>The first five: explain one file, summary, a specific question, whole-course revision, practice questions;</li><li>the assistant gets only the skill it asks for, with the course's file list, in one `outline` call;</li><li>each skill has its own completeness rule: a question never needs the whole course, and a revision goes lecture by lecture with a list of what is done and left;</li><li>each is at most 300 tokens, and what they share is written once;</li><li>the prompts for the same jobs use the same text;</li><li>the rule on drawings fits what the app can show, and a change to a skill is compared with answers without it, marked blind ([T151](../tasks/T151-skills-and-search.md));</li><li>without a skill, everything works as before, and a switch turns the skills off without a new build</li></ul> |
| R17 | A grade question uses the course's own weights ([D19](../tdr/D19-course-context-from-file-text.md), [T170](../tasks/T170-grade-context.md)): <ul><li>`outline(course, task="grades")` returns the pages of the course's files that look like its grade weights, in their own words, with file, `contentId` and page, instead of the file list;</li><li>only from files on the course page now that the student may read;</li><li>"found", "none in the files" and "not every file is read yet" are three different replies, and the last never reads as "none";</li><li>the skill makes the assistant show the calculation and its source, give a range for a grade that isn't out, and never use another university's rules;</li><li>nothing about the student is stored or shared for it</li></ul> |

## Non-goals

- Server-side summaries written by an LLM. Rejected ([D14](../tdr/D14-compact-complete-file-reading.md) option D): summaries drop information, which conflicts with lossless reading, and they add model cost and a provider in the data path ([P08](P08-privacy-and-trust.md)).
- Changing what is stored for each page, or re-extracting the shared cache, for compaction.
- A separate "prepare course" tool: `sync(course=…, include_files=true)` already downloads and reads a course's files.
- More worker containers or a bigger worker for OCR ([D14](../tdr/D14-compact-complete-file-reading.md) option I).
- Video or audio transcription, and Arabic OCR ([P04](P04-file-reading.md)).
- Writing graded work for the student.

## Acceptance criteria

- [ ] The benchmark runs on the synthetic fixtures (every type listed in R1), and its baseline is committed (R1, [T083](../tasks/T083-reading-benchmark.md)).
- [ ] The load test runs against a fake CMS, and its baseline is committed (R14, [T102](../tasks/T102-concurrency-load-test.md)).
- [ ] The owner received the baseline report before the first optimisation PR (R14).
- [ ] Coverage is 100% for every fixture after every change (R2).
- [ ] On the lecture fixtures with build steps and repeated headers, reading a whole file takes at least 40% fewer tokens than the baseline (R3, [T084](../tasks/T084-compact-page-text.md)).
- [ ] On every other type (lab sheet, scanned PDF, Word, Excel, ZIP, text), tokens are not higher than the baseline (R3).
- [ ] A file stored before compaction reads compactly, with the same fingerprint and the same search hits (R4).
- [ ] Every chunk's footer shows the percentage read and, until the last chunk, that the file is not finished. `still_processing` says what to do next (R5, [T085](../tasks/T085-token-budgeted-chunks.md)).
- [ ] `outline` returns a course outline with each file's state, and a file outline for every fixture type. It returns `not_found` for a file the student may not see. `search` notes unread files (R7, R8, [T086](../tasks/T086-outline-tool.md)).
- [ ] The prompts are listed by an MCP client and render with each argument. The server instructions carry the reading guidance and the completeness rule (R6, R9–R12, [T087](../tasks/T087-mcp-prompts.md)).
- [ ] An extract job queued behind a long OCR file runs before the rest of that file's OCR. A partly read file lists its pending pages (R13, [T101](../tasks/T101-worker-priority-chunked-ocr.md)).
- [ ] Each optimisation PR has a before/after table from the benchmark and the load test, and a final summary compares the whole baseline with the end result (R14).
- [ ] In a file with drawings, each important page of a part is attached with its number or listed with a `view_page` call, and coverage stays 100%. In an app that shows attached images, reading to "End of file" attaches every important image that is ready, each once; the others are told which pages hold them ([T149](../tasks/T149-fast-page-images.md)). A read before the images are ready returns its text after at most a few seconds (R15, [T145](../tasks/T145-lecture-images-with-text.md), [T147](../tasks/T147-images-per-part.md)).
- [ ] `outline` with a `task` returns the shared rules, that skill only and the same file list (`grades`: R17), with the same CMS requests. With the switch on, it returns the file list alone and the prompts have their earlier steps (R16, [T148](../tasks/T148-study-skills.md)).
- [ ] For each way real courses write their weights, `outline` with `grades` returns the page and its source. A student never gets a page of a file they may not read, or of a file that left the course page (R17, [T170](../tasks/T170-grade-context.md)).
- [ ] The manual real-world check after T087 shows the following (R9, R10, R14):
  - a full-course summary with one real section per file;
  - every file read to its last page;
  - a coverage line that matches the course.

## Open questions

| Question | Owner / when to decide |
|---|---|
| Thresholds, budgets and `outline` details | Decided in [D14](../tdr/D14-compact-complete-file-reading.md#open-points) (owner, 2026-12-21) |
| Smaller details left to each task (formula detection thresholds, Excel formula text, OCR batch time limit, how pending pages are tracked) | Decided in the tasks' Open questions, [T083](../tasks/T083-reading-benchmark.md) to [T087](../tasks/T087-mcp-prompts.md), [T101](../tasks/T101-worker-priority-chunked-ocr.md) and [T102](../tasks/T102-concurrency-load-test.md) (owner, 2026-12-21) |

## Related

- TDRs:
  - [D14](../tdr/D14-compact-complete-file-reading.md): this design
  - [D06](../tdr/D06-shared-file-cache-access-rule.md): shared file cache and access rule
  - [D07](../tdr/D07-hybrid-file-reading-libreoffice.md): text-first file reading
  - [D12](../tdr/D12-keep-originals-render-on-demand.md): originals kept, pages rendered on demand, important pages in advance
  - [D13](../tdr/D13-student-archive-import.md): text fingerprint for archive duplicates
  - [D15](../tdr/D15-azure-container-apps-hosting.md): production hosting
- PRDs: [P04](P04-file-reading.md) (file reading), [P05](P05-search-and-sync.md) (search and sync), [P09](P09-student-archive.md) (archive files are read the same way)
- Engineering: [design-system: chunking](../engineering/design-system.md#chunking), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [testing: reading benchmark](../engineering/testing.md#reading-benchmark)
- Milestone: M10. Order: [T083](../tasks/T083-reading-benchmark.md) and [T102](../tasks/T102-concurrency-load-test.md), then the baseline report, then [T101](../tasks/T101-worker-priority-chunked-ocr.md) and [T084](../tasks/T084-compact-page-text.md) to [T087](../tasks/T087-mcp-prompts.md) ([D14](../tdr/D14-compact-complete-file-reading.md) decision 1)
