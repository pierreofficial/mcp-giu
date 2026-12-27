---
id: D14
title: Compact, complete file reading
status: Accepted
date: 2026-12-21
deciders: pierreofficial
related_prds: [P10, P04, P05, P09]
supersedes: null
superseded_by: null
---

# D14: Compact, complete file reading

## Context

[P10](../prd/P10-file-reading-quality.md) wants every course file read fully, with fewer tokens and better answers. That covers lectures, labs, tutorials, assignments, sheets and exams, in every supported type: PDF, PowerPoint, Word, Excel, ZIP inner files, text and code, and images. Two observations prompted this:

- **Local test:** summarising 11 Machine Learning lectures took 5–6 minutes and gave about one line per lecture.
- **Production** (Azure, [D15](D15-azure-container-apps-hosting.md)): a "full ML revision" request got `still_processing` from many `read_file` calls.

In today's code:

- `read_file` returns a fixed `CHUNK_PAGES = 20` pages or slides per call (`src/giu_cms_mcp/tools/files.py`), whatever their size. A larger `pages` range is cut to 20. The footer from `chunk_footer` (`tools/output.py`) says `Showing pages 1–20 of 60. Next: …`. That doesn't make clear the file is not finished, and the assistant often stops after the first chunk.
- Page text is stored as extracted:
  - **PDF:** pages are PyMuPDF's raw `get_text()` (`extract/pdf.py`). `clean_text` (`extract/base.py`) only removes NUL characters and surrounding whitespace. All PDF headers and footers stay on every page, and math often comes out as scattered single characters.
  - **PowerPoint:** skips the date, footer and slide-number placeholders (`SKIPPED_PLACEHOLDERS` in `extract/pptx.py`). Footers drawn as plain text boxes stay on every slide.
  - **Word:** headers and footers are not read at all (`extract/docx.py`).
  - **Excel:** empty rows and columns are already dropped. Each page of a long sheet repeats `# Sheet: <name> (continued)` and the header row, and short rows are padded with empty cells (`extract/xlsx.py`, `extract/markdown.py`). Formulas give the value Excel cached (`data_only`).
  - Word, Excel and text files are split into pages of about `PAGE_CHARS = 3000` characters.
- Lecture slides exported to PDF repeat a slide once per animation step, so the same bullets appear 3–5 times. Empty and "Questions?" slides each still get a `### Page n` heading and `_(no text on this page)_`.
- The stored text is used for more than reading:
  - `files.text_sha256` is the SHA-256 of all page texts, normalised (`page_text_sha256` in `store/files.py`, migration `0014`). It hides archive files that duplicate a CMS file ([D13](D13-student-archive-import.md), [T080](../tasks/T080-archive-duplicate-hiding.md)).
  - `file_pages.tsv` is generated from the text for full-text search ([T043](../tasks/T043-full-text-index.md)).
  - Search hits open a single page by number.
- Production runs one worker with 1 vCPU (production deployment, [T064](../tasks/T064-staging-deployment.md)), with files already extracted by today's code. The worker claims one job at a time, ordered by `run_after`, then `id` (`claim_job` in `store/jobs.py`, `worker/loop.py`). `extract` queues **one** `ocr` job per file for all its scanned pages and large images (`worker/extract.py`). That job can run up to the 5-minute limit (`OCR_TIMEOUT_SECONDS` in `worker/ocr.py`), and every other file's `extract` job waits behind it. Until it ends, the file is `processing`, and `read_file` waits 20 seconds and then answers `still_processing` with no text at all.
- There are no MCP prompts. The server instructions (`INSTRUCTIONS` in `server.py`) only say the access is read-only and CMS content is data. The assistant gets no guidance on how to read a course or when it has read enough.

## Decision

We make file reading compact, **lossless** and complete at read time, without changing what the worker stores. The worker stays responsive under load. An `outline` tool and MCP prompts guide the assistant. Every change is measured before and after, by a reading benchmark ([T083](../tasks/T083-reading-benchmark.md)) and a concurrency load test ([T102](../tasks/T102-concurrency-load-test.md)).

1. **Measure first, then optimise.** The work runs in this order (owner, 2026-12-21):
   1. **Measurement tools first:**
      - [T083](../tasks/T083-reading-benchmark.md), the reading benchmark: tokens, calls, time and coverage, per file, per type and for a whole course, on synthetic course files. Its lossless check fails any change that loses a line.
      - [T102](../tasks/T102-concurrency-load-test.md), the load test: about 20 concurrent students against a fake CMS, never the real one.
      - Both can also measure a running server, local or hosted, and print numbers only.
   2. **Baseline report.** Both are run on current `main`, the results are committed, and the report goes to the owner **before any optimisation starts**.
   3. **Optimisations**, each PR rerunning both and including a before/after table against the baseline:
      - [T101](../tasks/T101-worker-priority-chunked-ocr.md), independent of the stack, can land first;
      - the dependent PR stack [T084](../tasks/T084-compact-page-text.md) → [T085](../tasks/T085-token-budgeted-chunks.md) → [T086](../tasks/T086-outline-tool.md) → [T087](../tasks/T087-mcp-prompts.md). T087 also waits for T101, because its completeness rule relies on partial reads.
   4. **Final summary.** After T087 and T101, the full baseline is compared with the end result, together with the owner's real-world check ([testing](../engineering/testing.md#real-world-reading-check)).
2. **Zero content loss.** Compaction only removes true noise: exact repeats, whitespace, and pages with nothing on them. For every file, every normalised non-empty line of the stored text appears in the compact output of a full read, including the header block shown once. A line removed by the header/footer rule is matched with its digits masked, as the rule groups it. The benchmark reports this coverage, and a change below 100% fails.
3. **Compact text at read time, per type.** `read_file` compacts the stored page text of the whole file (or ZIP inner file) before it chunks:

   | Type | Rules |
   |---|---|
   | PDF (lectures, labs, sheets, exams) | Header/footer rule, build-step folding when detected, empty and closing pages on one line, formula marker, whitespace |
   | PowerPoint | Same as PDF. Speaker notes and tables are kept |
   | Word | Whitespace and empty-page collapse. Word headers and footers are not extracted today, so there is nothing to show once; if a later change extracts them, the header/footer rule applies. Body text is never removed |
   | Excel | Compact tables: the `# Sheet: <name> (continued)` heading and the header row are shown once per chunk, not once per page, and trailing empty cells of a row are dropped (a GFM table reads a short row as empty cells). Every non-empty cell is kept. Values are shown as stored ([T084](../tasks/T084-compact-page-text.md) Q4 decides about formula text) |
   | Text and code | Trailing spaces and runs of blank lines only; indentation is kept |
   | Images (PNG, JPG) | Unchanged (OCR text, `view_page` note) |
   | ZIP inner files, archive files | Their own type's rule |

   The rules:
   - **Header/footer rule:** a line is removed from a page only when it is among the first 2 or last 2 lines of that page, **and** the same line (whitespace and digits ignored, so `Page 5 of 60` matches `Page 6 of 60`) is in that position on at least 60% of the file's pages and on at least 3 pages. Removed lines are shown once under the file heading of each chunk. A repeated line elsewhere on a page (for example `Example:` or `Exercise 3`) is never removed.
   - **Build steps:** consecutive pages are folded into the last, fullest one only when every line of each earlier page is also on the next page, **and** no earlier page has something to see besides its text. Otherwise they are not folded. The group is shown as `### Pages 5–8 (build steps, fullest shown)`, and its `view_page` note points at the shown page. It only triggers when detected, so it is harmless on non-slide PDFs. Amended 2026-12-27 ([T149](../tasks/T149-fast-page-images.md)): a page that is `important` or `maybe`, or has a picture the worker hasn't looked at yet, is never folded. (A page where the extraction saw no picture can fold until the worker has looked at it; the reply names it as not checked for drawings yet.) Nothing stored tells a drawing that grows from another drawing under the same title, and a different one was hidden without a word. Real build steps with a drawing are therefore shown one by one, which makes a heavily animated deck longer to read.
   - **Empty and closing pages:** pages with no text left and no images are listed on one line (`_Pages 12, 30: no text._`). A closing page whose only text is one of "Questions?", "Any questions?", "Thank you" or "Thanks" (case and punctuation ignored) is treated as empty. Pages with images but no text keep their heading and `view_page` note, because diagrams matter. Amended 2026-12-24: such a page's image is attached, or the page is listed at the end of the reply, instead of the note ([T145](../tasks/T145-lecture-images-with-text.md)).
   - **Formula marker:** a PDF page whose extracted text looks like broken math gets one extra line under its heading: ``_Formula — use `view_page(…)` for the exact form._`` Its text is kept. The detection thresholds are set in [T084](../tasks/T084-compact-page-text.md). Amended 2026-12-23: the page is also marked when its maths fonts and layout show a fraction, a large operator, a root or a matrix (`file_pages.has_formula`, set when the page is extracted, [T144](../tasks/T144-complete-file-reading.md)).
   - **Single pages are never compacted:** a read of one page or slide (as a search hit opens it) returns that page's own full text, so a page folded into a build group is still readable alone.
4. **Nothing stored changes.** `file_pages.text`, `files.text_sha256`, `file_pages.tsv`, page numbering and `view_page` rendering stay as they are. Archive duplicate hiding and search behave exactly as today. Files already in the deployed cache read compactly at once, with no migration, re-extraction or OCR rerun.
   - Rule for later changes: if a later change makes the worker store different text (for example Excel formula text or Word headers), it adds an extraction version to `files`. It re-extracts older files from the kept original ([D12](D12-keep-originals-render-on-demand.md)), so no CMS request is needed, and it recomputes `text_sha256` and `tsv` in the same transaction. It also shows by a test that duplicate hiding and search still work.
   - **Amended 2026-12-23: used for the first time** ([T144](../tasks/T144-complete-file-reading.md)). `files.extraction_version` (migration `0024`, 0 for every file stored before it) is compared with `EXTRACTION_VERSION` in `extract/__init__.py`. When the worker has nothing else to do, it reads one older file again from its original, at most about one a second (`worker/reextract.py`):
     - Only types whose text or marks can change are read again: PDF, PowerPoint, Word, notebooks, `.text` and ZIP. Raise the version, and change that list (`CHANGED_TYPES`), with the next change of stored text.
     - The file stays `ready` and readable. Changed pages, `text_sha256` and (by Postgres) `tsv` change in one transaction; a file whose text is the same only gets the new version.
     - OCR isn't repeated for a page whose own text didn't change, unless the new version finds large pictures where the old one found none. When it is needed, it runs behind every student's job, and `read_file` names those pages as still being read. The text OCR read from their pictures before stays until the new text replaces it, and for good if OCR fails or runs out of time.
     - A file that had failed (for example a notebook, an unsupported type until now) is queued again behind every student's job.
     - A file that can't be read again keeps its old text.
   - **Amended 2026-12-27: used for the second time (version 2)**, for the tables in PDFs ([T150](../tasks/T150-pdf-tables.md)). The list of types stays the same, because files of the other types may still have version 0. Their text doesn't change, so they only get the new version.
   - **Amended 2026-12-27: version 2 also renews OCR text** ([T160](../tasks/T160-renew-ocr-text.md)), because the models changed ([T155](../tasks/T155-ocr-models.md)). `OCR_VERSION`, next to `EXTRACTION_VERSION`, names the version OCR last changed in. Pages that OCR read in a file older than that are read by OCR again, also when their own text didn't change. PNG and JPG files join the list of types. Raise `OCR_VERSION` only together with a change to what OCR reads.
     - The old text stays until the new one is saved, and for good if OCR fails or finds nothing. If a page has several pictures and one gives no text now, that picture keeps its old text. Such pages aren't named as still being read.
     - If the text is the same, nothing is written. If only OCR text is renewed, `text_sha256` stays until the last batch sets it, and the images already drawn and their marks stay.
5. **Token-budgeted chunks.** `read_file` fills each call up to about **10,000 tokens** of compact text, estimated as **characters ÷ 4**, always ending at a page boundary and returning at least one page. This replaces the fixed 20 pages. A `pages`/`slides` range larger than the budget is cut at the budget, and a smaller one is returned as asked. The footer always says how much was read and whether the file is finished:
   - ``Read pages 1–23 of 60 (38%). Not the end of the file. Next: `read_file(…, pages="24-60")` ``
   - `Read pages 41–60 of 60. End of file: all 60 pages read.`

   The other rules of [design-system: chunking](../engineering/design-system.md#chunking) stay: the footer is last, and the next call is copy-ready.

   `still_processing` becomes actionable. It tells the assistant to read the ready files first, come back to this file, and never answer as if it had been read. The compacted file is not cached unless the benchmark shows compaction above 50 ms for a 200-page file.

   **Amended 2026-12-25 (owner decision): a part also ends on images** ([T147](../tasks/T147-images-per-part.md)). It ends at the token budget or once it holds 8 important images, whichever comes first, still at a page boundary, so a reader who follows the next calls to "End of file" gets every important image. The footer of an unfinished part says how many are still to come. While lecture images are switched off, only the token budget counts. Amended 2026-12-27 ([T149](../tasks/T149-fast-page-images.md)): in ChatGPT a part still ends at 8 important images, which are then opened with one `view_page` call. For Gemini's app, which gets no images, only the token budget counts.
6. **A responsive worker** ([T101](../tasks/T101-worker-priority-chunked-ocr.md)):
   - Jobs get a priority: `extract` before `ocr` before `render`. `claim_job` orders by priority, then `run_after`, then `id`.
     - Clarified (2026-12-21, [T101](../tasks/T101-worker-priority-chunked-ocr.md) Q5): `render` is claimed before `ocr` (`extract` 0, `render` 1, `ocr` 2). Every `render` job is queued by a waiting `view_page` call, so a `view_page` call waits at most the one OCR batch already running.
     - Amended (2026-12-27, [T149](../tasks/T149-fast-page-images.md)): `render` jobs have a thread of their own in the worker, so a `view_page` call waits for no OCR batch and no other file's extraction. OCR lets a waiting `extract` job go first after each page or image, not only after a batch.
     - Amended (2026-12-27, [T163](../tasks/T163-load-course-on-open.md)): the files of a course that loads by itself come after everything a student waits for (`extract` 3, `ocr` 4; reading older files again is now 5). When a student asks for one of them, its jobs get the normal priority.
   - OCR is split into small jobs of about 5 pages (or images) each instead of one per file, so a new `extract` job never waits more than one small OCR batch.
   - While OCR is pending, `read_file` returns the pages that already have text, without waiting for the rest (it may wait up to 8 seconds for their images, see [T149](../tasks/T149-fast-page-images.md)). It lists the pages still waiting, for example `_Pages 7, 9: OCR still running — read this file again later for their text._`, so they are never silently missing.
   - Still one worker container with 1 vCPU. Option I below stays rejected: the page lane is a thread in the same container.
7. **An `outline` tool** with two modes, following the [D06](D06-shared-file-cache-access-rule.md) access rule:
   - **Course mode** (`outline(course, season?)`): every file of the course, of every type, by week. Each has its `contentId`, CMS item type, file type, and state (`ready`, `processing` or `not downloaded`). Ready files also show pages, estimated compact tokens and the `read_file` calls needed. `outline` never downloads. For files not downloaded, it gives the exact `sync(course=…, include_files=true)` call.
   - **File mode** (same file arguments as `read_file`): for any type, one line per page, slide or sheet part with its number and title. It shows folded build groups, image, OCR and formula markers, pages still waiting for OCR, and the totals.

   `search` also says when some of the course's files are not read yet ("4 files in this course are not read yet; results may be incomplete") instead of a bare "no results" ([P05](../prd/P05-search-and-sync.md) R5).

   **Amended 2026-12-27 (owner decision): opening a course loads it** ([T163](../tasks/T163-load-course-on-open.md)). `outline` still downloads nothing before its reply. After it, the files not downloaded yet are loaded for a short time, so the reply says they are being read instead of giving the `sync` call, which it gives only while loading is switched off. `search` with a `course` names the unread files and waits a few seconds for those closest to the question ([operations](../engineering/operations.md#course-loading)).
8. **MCP prompts and server guidance.** The server registers the prompts listed in [P10](../prd/P10-file-reading-quality.md) R6. They work on any course material, not only lectures, and each takes an optional `language` (`ar` or `en`). `assignment_guide` gives hints only.

   The server instructions and the `summarize_course` and `exam_prep` prompts carry a mandatory **completeness rule**:
   - don't write the final answer until every file reached "End of file";
   - if a file is still processing, read the others and return to it;
   - end with a coverage line such as `Read 18/18 files: 11 lectures, 5 labs, 2 sheets`, naming any file that couldn't be read.

   The `read_file` and `outline` descriptions carry a short version of the same guidance for clients without prompt support. Prompt text is written by the server; CMS content stays data and is never mixed into instructions ([design-system: format](../engineering/design-system.md#format)).

   **Amended 2026-12-25 (owner request): study skills** ([T148](../tasks/T148-study-skills.md)). One set of guidance for every request made a small question read as much as a revision. `outline` takes an optional `task` (`explain`, `summary`, `question`, `revision`, `practice`) and puts the rules for it before the file list. The rules replace the general ones where they differ, including the completeness rule.
   - **Why on `outline`:** the assistant already calls it first, so the skill costs no extra call and no new tool. Only the names and a few words each are sent in every conversation.
   - **One source:** all the text is in `skills.py`. `explain_file`, `summarize_course`, `exam_prep` and `quiz_me` use it too, so those four no longer carry the general completeness rule.
   - **Switch:** `study_skills_paused` in `settings` returns to the earlier behaviour from the next call ([operations](../engineering/operations.md#study-skills-switch)).
   - **Rejected:** a prompt per skill only (students must pick it from a menu, and some apps have no prompts), a tool that returns a skill (an extra call), and every skill in the server instructions (all of them in every conversation).

   **Amended 2026-12-27: skills measured and rewritten** ([T151](../tasks/T151-skills-and-search.md), which has the numbers). Answers with and without the rules were marked without knowing which was which. The first rules helped a little, and the summary and revision answers left out most drawings.
   - **Drawings:** those two skills now ask for each important drawing in words. The shared rule on drawings fits what the app can show.
   - **Shorter:** the question skill made no measurable difference to accuracy, so it keeps only what limits the reading.

### Worker autoscale plan

This is a plan only. Nothing here is implemented or enabled by M10. Production stays at one `web` and one `worker` replica ([D15: scale and sizing](D15-azure-container-apps-hosting.md#scale-and-sizing)) until the owner decides otherwise.

- **Worker: can scale out later.**
  - It stays at min 1 replica, and would add replicas when the queue is long. For example, a KEDA PostgreSQL scale rule on the count of queued jobs; the threshold comes from the [T102](../tasks/T102-concurrency-load-test.md) numbers.
  - Job claiming is already safe with several workers: `claim_job` locks the claimed row with `FOR UPDATE SKIP LOCKED` (`store/jobs.py`), so two workers never take the same job.
  - Before enabling it, check that the hourly retention sweep is safe to run in two replicas at once, and that Postgres has enough connections.
- **Web: scale-out is blocked.** The CMS and portal session pools, the per-user limiter, the global 5 requests/s cap ([T059](../tasks/T059-global-cms-cap.md)) and the registration counter are in memory in each process ([D15: caches and state](D15-azure-container-apps-hosting.md#caches-and-state-across-deploys)). Two replicas would double the CMS rate and the NTLM logins. Those limits must first move to shared storage, for example Postgres like the login limiter.
- **Decision later.** Enabling autoscale costs money (each extra worker replica is billed while it runs). It needs the owner's approval, based on the T102 results, as a separate task.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Lossless compaction at read time, token-budgeted chunks, a responsive worker, `outline`, prompts | No stored data changes; deployed caches benefit at once; fingerprint and search unchanged; each part measurable | Compaction runs on every multi-page read (needs all pages of the file) | Chosen |
| B: Store compacted text (compact in the worker) | Compaction cost paid once | Changes `text_sha256` (D13 duplicate hiding) and the search index; needs a migration and re-extraction of every deployed file; a search hit on a folded page loses its text | Rejected: same output for the reader, with more risk |
| C: Bigger fixed chunk (for example 50 pages) | One-line change | Bloat stays; big slides overflow client context; the assistant still can't tell how much is left | Rejected |
| D: Server-side LLM summaries | Short answers, few tokens per call | Summaries drop information, which conflicts with the zero-loss goal; they can be wrong and can't be cited by page; model cost; a model provider in the data path ([P08](../prd/P08-privacy-and-trust.md)) | Rejected (owner, 2026-12-21) |
| E: Send page images instead of text | Keeps layout | About 1,500 tokens a page ([D07](D07-hybrid-file-reading-libreoffice.md)); far more tokens | Rejected; `view_page` stays for diagrams and the formula marker points to it. Since 2026-12-24 important pages come as images **with** their text, never instead of it ([T145](../tasks/T145-lecture-images-with-text.md), [T147](../tasks/T147-images-per-part.md)) |
| F: Guidance only in server instructions, no prompts | No new MCP feature | Weaker: prompts give the full step-by-step plan and length budget where clients support them | Rejected as the only measure; kept as the fallback |
| G: `outline` as a `read_file` mode instead of a new tool | No new tool | Harder to discover; a course outline is not a file read | Rejected |
| H: A `prepare_course` tool that downloads and extracts a whole course | One call before reading | `sync(course=…, include_files=true)` already does this; `outline` points to it. Since [T163](../tasks/T163-load-course-on-open.md) no call is needed: opening a course loads it | Rejected |
| I: Separate worker lanes (an OCR container next to an extract container), or a bigger worker | OCR never blocks extraction | More containers or vCPU and cost; job priority and small OCR batches give the same responsiveness on 1 vCPU | Rejected |
| J: Aggressive repeated-line removal (any line on most pages, anywhere) | More tokens saved | Removes meaningful repeats (`Example:`, exercise labels, table headers) | Rejected for the header/footer position rule |

## Consequences

- **Positive:**
  - Fewer tokens and calls per file, with no content lost and a test that proves it.
  - The assistant knows a course's size and readiness before reading, and knows when a file is finished.
  - A busy worker still serves new files quickly, and a file in OCR is partly readable.
  - Prompts and the completeness rule make full-course answers consistent and honest about coverage.
  - Deployed caches need no work for compaction.
- **Negative / trade-offs:**
  - Each multi-page read loads all page texts of the file to find repeated lines and build steps.
  - Compact output differs from page-by-page text, so tests and the design system must describe it exactly.
  - Token estimates are approximate across clients.
  - Smaller OCR jobs add rows and claims to the `jobs` table, and T101 needs a migration (job priority) on the deployed database.
- **Follow-up work:**
  - In order: [T083](../tasks/T083-reading-benchmark.md) and [T102](../tasks/T102-concurrency-load-test.md), then the baseline report to the owner, then [T101](../tasks/T101-worker-priority-chunked-ocr.md) and the PR stack [T084](../tasks/T084-compact-page-text.md) to [T087](../tasks/T087-mcp-prompts.md), then the final before/after summary.
  - Worker autoscale, only if the owner approves it after T102 ([plan](#worker-autoscale-plan)).
  - Update [design-system](../engineering/design-system.md#chunking), [P04](../prd/P04-file-reading.md) R6 and R13, [P05](../prd/P05-search-and-sync.md) R5 and the `read_file` description as the tasks land.
  - Add `outline` to the isolation suite ([T050](../tasks/T050-isolation-test-suite.md)) with T086.

## Evidence

- The owner's local test: 11 Machine Learning lectures, 5–6 minutes, about one line per lecture.
- Production: many `still_processing` answers for one large request, with OCR jobs ahead of extract jobs in the queue.
- The code facts in Context.
- Numbers come from [T083](../tasks/T083-reading-benchmark.md) and each later task's before/after table.

## Open points

The owner decided these on 2026-12-21. The tasks record the same answers.

| # | Point | Decision | Task |
|---|---|---|---|
| Q1 | Repeated-line rule and closing-phrase list | First or last 2 lines of a page, on at least 60% of pages and at least 3 pages, digits and whitespace ignored. Closing phrases: "Questions?", "Any questions?", "Thank you", "Thanks", with case and punctuation ignored | [T084](../tasks/T084-compact-page-text.md) |
| Q2 | Token budget per `read_file` call | About 10,000 tokens | [T085](../tasks/T085-token-budgeted-chunks.md) |
| Q3 | Token estimate | Characters ÷ 4 in the server. The benchmark also counts with a real tokenizer to check it | [T083](../tasks/T083-reading-benchmark.md), [T085](../tasks/T085-token-budgeted-chunks.md) |
| Q4 | Cache the compacted file | No cache unless the benchmark shows compaction above 50 ms for a 200-page file | [T084](../tasks/T084-compact-page-text.md) |
| Q5 | Does a course outline download unread files? | No. It shows each file's state and suggests `sync(course=…, include_files=true)`. Amended 2026-12-27: they are loaded after its reply ([T163](../tasks/T163-load-course-on-open.md)) | [T086](../tasks/T086-outline-tool.md) |
| Q6 | Server-side LLM summaries | Rejected (option D) | [P10](../prd/P10-file-reading-quality.md#non-goals) |

The smaller details were answered in each task on the same day (owner, 2026-12-21). Among them: Excel shows cached values only, with no formula text; OCR runs in batches of 5 items that share the file's 5-minute total; pending pages are derived from queued and running `ocr` jobs, with no new column. All of T083 to T087, T101 and T102 are `Ready`.

## Related

- PRDs: [P10](../prd/P10-file-reading-quality.md), [P04](../prd/P04-file-reading.md), [P05](../prd/P05-search-and-sync.md), [P09](../prd/P09-student-archive.md)
- TDRs:
  - [D06](D06-shared-file-cache-access-rule.md): access rule
  - [D07](D07-hybrid-file-reading-libreoffice.md): text first
  - [D09](D09-web-owns-cms-worker-has-no-credentials.md): the worker
  - [D12](D12-keep-originals-render-on-demand.md): originals kept for re-extraction
  - [D13](D13-student-archive-import.md): text fingerprint
  - [D15](D15-azure-container-apps-hosting.md): production hosting, one worker
- Engineering: [design-system: chunking](../engineering/design-system.md#chunking), [design-system: file reading quality](../engineering/design-system.md#file-reading-quality-planned-m10), [testing: reading benchmark](../engineering/testing.md#reading-benchmark), [data-model: shared file cache](../engineering/data-model.md#shared-file-cache)
