# Testing

How the code is tested from M1 onward. Every PR keeps CI green. Related: [security](security.md), [cms-reference](cms-reference.md), [pre-PR security check skill](../../.github/skills/pre-pr-security-check/SKILL.md).

## Test layers

| Layer | What | Where it runs | From |
|---|---|---|---|
| Parser unit tests | Each CMS parser against synthetic HTML fixtures | CI, local | M1 |
| Allow-list tests | Allowed and blocked requests | CI, local | M1 |
| Session and auth tests | Session pool, re-authentication, no retry on 401 (fake CMS) | CI, local | M1 |
| Tool tests | Each MCP tool end to end against a fake CMS and a real Postgres | CI, local | M1–M5 |
| Extractor and renderer tests | Generated PDF/PPTX/DOCX/XLSX/ZIP files; text and images | Inside the Docker image (LibreOffice present) | M4 |
| Store and search tests | Cache TTLs, `refresh: true`, full-text search, announcement diffs | CI with Postgres | M5 |
| Security and isolation tests | Two fake users, vault, logs | CI with Postgres | M5–M6 |
| OAuth tests | Authorization code + PKCE, dynamic client registration, refresh, revoke | CI, with the MCP SDK's test client | M6 |
| Live smoke test | Read-only calls against the real CMS | Developer machine only, opt-in (`GIU_LIVE=1`) | M1 |
| Reading benchmark | Tokens, calls, time and lossless coverage of reading every file type ([Reading benchmark](#reading-benchmark)) | Fixture mode: CI (every fixture, coverage only) and local. Server mode: developer machine, local or hosted server | M10 |
| Load test | About 20 concurrent students against a fake CMS: latency, worker queue, CMS cap, CPU and memory ([Load test](#load-test)) | CI (3-student check) and a GitHub runner, or a runner and a developer machine (full run) | M10 |

Tooling: `pytest`. The fake CMS is a custom `requests` transport adapter (see [Fake CMS](#fake-cms)). Proposed helpers: `pytest-asyncio`, `freezegun` or an injected clock for TTLs. Lint and format: `ruff`. Type checking: `mypy`. Both are enforced in CI. The remaining helper choices are made in M1.

## Fixtures

**All fixtures are synthetic. No real CMS HTML, no real names, no real student IDs, no real messages, ever.** The repository will become public.

- Location (proposed): `tests/fixtures/cms/<page>/<case>.html`, plus `tests/fixtures/files/` for generated documents.
- Write each fixture by hand from the structure in [cms-reference](cms-reference.md): keep the element IDs, classes and nesting the parser relies on; fill text with obvious fakes (`Student One`, `Dr. Example`, `CSEN 000 – Example Course`).
- Course and season IDs and URL patterns are fine to use (for example course 2617, season 70).
- One fixture per case the parser must handle. Typical set for a page:
  - `normal`: a typical page.
  - `empty`: no items or no announcements.
  - `edge`: long text, tables inside announcements, Arabic text, unusual item types.
  - `does_not_exist`: the HTTP 200 "does not exist" page ([cms-reference](cms-reference.md#error-page-detection)). The client checks for the error page before any parser runs, so its fixtures are shared in `tests/fixtures/cms/error_page/`: `does_not_exist.html` (a missing page) and `unhandled_exception.html` (an unknown course ID). `tests/unit/test_cms_error_page.py` serves them from `FakeCms`.
  - `layout_changed`: a required element removed, which must raise `LayoutChanged`.
- Announcement change tracking uses two versions of the same fixture (for example a quiz moved from Sunday to Tuesday) and checks the diff.
- Generated files (PDF, scanned PDF, PPTX, DOCX, XLSX, ZIP) are created by a script at test time or committed small and synthetic. A "scanned" PDF is an image of rendered fake text, to exercise OCR. PDF, PPTX and DOCX fixtures with a large image of rendered fake text exercise embedded-image OCR.
- When the live CMS shows a new case, **describe** it and write a new synthetic fixture. Never save the live page into the repo ([live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md)).

## Fake CMS

Tests never reach `cms.giu-uni.de`, except the opt-in live smoke test.

- `FakeCms` in `tests/fake_cms.py` is a `requests` transport adapter, passed to `CmsClient` as its transport. It serves pages by path and records every request.
- It runs the server side of the NTLM handshake and checks the NTLMv2 response against the fake account's NT hash, so a wrong password gets a real 401.
- It can answer 401 to test lockout protection, and return the "does not exist" page.
- The `fake_cms` fixture in `tests/conftest.py` asserts at the end of every test that all recorded requests passed the allow-list.
- The session pool tests (`tests/unit/test_session_pool.py`) build clients with `SessionPool(client_factory=...)`, and use a second `FakeCms` that accepts another fake account to check that two users never share a session.
- The rate limiter tests (`tests/unit/test_rate_limiter.py`) pass `RateLimiter(clock=...)` a fake clock, so they check the burst and the per-minute limit without sleeping. The waiting tests (`tests/unit/test_rate_limit_waiting.py`) also pass it sleeps that move that clock, so a 15-second wait takes no time.

## Security and isolation tests

Required before M6 is done, and kept forever.

| Test | Expectation |
|---|---|
| Two users, same course | User A's cached course page, announcement history, notifications and chat are never returned to user B |
| Search isolation | A phrase only in user A's announcements is not found by user B |
| Shared file access rule | User B can't `read_file`/`view_page` or get search hits for a file until a course page fetched with B's session links it; then B can |
| Vault isolation | B's token can't decrypt A's entry; a stolen database row without a token can't be decrypted |
| Disconnect | Disconnecting one connection deletes its entry and revokes its tokens; another connection of the same user keeps working |
| No retry on 401 | After a 401, exactly one CMS request was made, the entry is `invalid` and later calls send nothing |
| Login limiter | After the limit, attempts are rejected and the fake CMS sees no request |
| Allow-list | Each blocked request (`Goajax2`, `senddata1`, `DeleteaPost`, SignalR, a postback, another host) raises and is never sent |
| Logs contain no secrets | A full fake session (login, tools, 401) runs with log capture; no password, NT hash, key, token, cookie, username or message text appears |
| Tool output contains no secrets | Same, on tool results and error messages |

## Live smoke test

- Opt-in: runs only when `GIU_LIVE=1`; skipped otherwise, and never in CI (skipped whenever `CI` is set, even with `GIU_LIVE=1`).
- Uses the developer's own account from environment variables. Never prints, logs or commits them.
- Read-only: only allow-listed requests, few of them, with the normal rate limiter.
- Checks structure, not content: `list_courses` returns at least one course, a course page parses, notifications parse.
- Never stores responses to disk. Follow the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md).
- Run it with your account in the git-ignored `.env` (one CMS login per live test):

  ```powershell
  $env:GIU_LIVE = "1"; uv run --env-file .env pytest tests/live; Remove-Item env:GIU_LIVE
  ```

  In bash: `GIU_LIVE=1 uv run --env-file .env pytest tests/live`.

How it works ([T013](../tasks/T013-live-smoke-test.md)):

- Live tests live in `tests/live/`. Its `conftest.py` marks each one `live` (so `-m "not live"` also excludes them) and skips it unless live mode is on. A missing `GIU_USERNAME` or `GIU_PASSWORD` fails the test, naming the variable only. The `cms_account` fixture returns both as `Secret`s.
- Nothing from a response reaches pytest's output: captured stdout, stderr and logs are dropped from live test reports, and a failure shows only its location, the exception type and the message of an `assert` or `pytest.fail`. Live tests refuse to run with `-s` or live logging.
- Live test modules put `PYTEST_DONT_REWRITE` in their docstring, so a failed `assert` shows its hand-written message and never the values it compared. Write messages with structure and counts only ("row 3: courseId is not a number").
- `tests/live/test_live_courses.py` calls `list_courses` through an in-process MCP client on the dev-mode server and checks the heading, the table header and each row (numeric course ID, the heading's season ID, Active `yes` or `no (status)`). Later tasks add their own live tests here.
- `tests/unit/test_live_guard.py` checks these guards on a fake live folder.

## Reading benchmark

Built in M10 ([T083](../tasks/T083-reading-benchmark.md), [P10](../prd/P10-file-reading-quality.md) R1, R2 and R14, [D14](../tdr/D14-compact-complete-file-reading.md)). The script is `tests/benchmark/reading.py` (not collected by pytest), and results go to [reading-benchmark](reading-benchmark.md) ([T083](../tasks/T083-reading-benchmark.md) Q1). Tokens are counted as characters ÷ 4 (the server's estimate) and with `tiktoken` `o200k_base` (a dev-only dependency), side by side; `--no-tiktoken` keeps only the estimate.

- **Fixture mode:** synthetic course files of every type (`tests/reading_fixtures.py`), read through the in-process dev server on `FakeCms`, with worker jobs run while a tool waits:
  - F1 lecture slides as PDF (animation build steps, repeated headers, a formula page) and F2 as PowerPoint;
  - F3 a scanned PDF and F4 a lab-sheet PDF;
  - F5 a Word assignment, F6 an Excel sheet and F7 a ZIP;
  - course C, 18 fake course files: lectures, labs and sheets.

  A simulated reader follows each footer's next call until "End of file". Per file, per type and for course C, it records pages, calls, tokens per call and in total (both counts), coverage after the first call and at the end (lines and markers), and time. It needs a Postgres on `DATABASE_URL` (for example `docker compose up -d postgres`), where it creates a scratch database and drops it afterwards:

  ```powershell
  uv run --env-file .env python tests/benchmark/reading.py            # print the tables
  uv run --env-file .env python tests/benchmark/reading.py --write    # also update reading-benchmark.md
  uv run --env-file .env python tests/benchmark/reading.py --only lab_files.zip assignment.docx
  ```

  It exits 1 if a fixture loses a line or fails to read. `--write` replaces only the T083 section of the results file.
- **Lossless check** (`tests/benchmark/lossless.py`): every normalised non-empty line of the stored page text must appear in the output of a full read, including a header block shown once. A line the D14 header/footer rule would group (in the first or last two lines of at least 60% of the pages, and of at least 3) is matched with its digits masked. `tests/integration/test_reading_benchmark.py` runs fixture mode on every fixture in CI and fails below 100% final coverage, with no time thresholds, so no change can lose content. `tests/unit/test_reading_lossless.py` checks the check itself.
- **Server mode:** the same reader against a running server. It reads the files you name, twice, to show a cold and a warm cache. It prints numbers only, with files named `file 1`, `file 2` unless you pass `--label`: no file text, titles, course names or credentials, and it writes nothing to the repository. The integration test checks this on the in-process server.
  - Local: `--stdio` launches `mcp-giu stdio` and a worker with your own account from the git-ignored `.env` (`--no-worker` if a worker is already running):

    ```powershell
    uv run --env-file .env python tests/benchmark/reading.py server --stdio --course 2617 --season 70 --content 101 102
    ```

  - Hosted: `--url` logs in through the MCP SDK's OAuth flow, which opens the login page in a browser. The token is kept in memory only, never printed or saved:

    ```powershell
    uv run python tests/benchmark/reading.py server --url https://HOST/mcp --course 2617 --season 70 --content 101 102
    ```

- **Planning benchmark** ([T086](../tasks/T086-outline-tool.md)): `uv run python tests/benchmark/planning.py` (needs `DATABASE_URL`) prints, for course C, what it costs to learn the files' sizes before reading: `get_course` plus the first `read_file` call of each file, against `outline`. It also prints each file's first `read_file` call against its `outline`. The `outline` rows are skipped on code without the tool, so the same script gives the before and the after. Since [T087](../tasks/T087-mcp-prompts.md) it also follows the `summarize_course` prompt's plan on course C (`outline` on the course, then every file read to "End of file") and prints its calls, tokens and line and marker coverage.
- **Lecture images on your own files** ([T145](../tasks/T145-lecture-images-with-text.md)): `uv run python tests/benchmark/images.py FOLDER` (needs `DATABASE_URL`) reads every PDF, PPTX, DOCX, PNG and JPG directly in `FOLDER` and prints, per file, the first read, the background work, the pages chosen, the images stored, and the time and size of cached `read_file` calls; then how long small new files wait while the worker does the whole folder. `--cap 5` tries another number of images a reply. It uses a scratch database and file store, contacts no CMS, and prints numbers, not file names, so real course files can stay outside the repo. With `PYTHONPATH` set to an older checkout's `src` it measures that version. Results for public PDFs are in [reading-benchmark](reading-benchmark.md).
- **Page images** ([T149](../tasks/T149-fast-page-images.md)): `python tests/benchmark/page_images.py FOLDER` measures 1, 8 and 16 `view_page` pages asked for at once, idle and while OCR runs, the time to a new file's text and first images, and the size of a reply for each app. `--app ChatGPT` reads the new files as that app; without it they are read as an unknown app, which gets what Claude gets. Unlike the others it needs a worker that is already running on the same `DATABASE_URL` and file store, so the worker can run in a container with production's limits (`docker run --cpus 1 --memory 2g … worker`). It works on older checkouts too. Use a scratch database: it deletes and rewrites the rows of its files.
- **Search quality** ([T151](../tasks/T151-skills-and-search.md)): `uv run python tests/benchmark/search_quality.py FOLDER` (needs `DATABASE_URL`) prints how often `search` has the right page in its first 1, 3 and 10 results, for 84 questions in English, Arabic and Franco (`search_questions.json`), with the index size and search times. The questions are about 18 public PDFs that aren't in the repo: without them it lists each one's source, and it recognises them by hash. `--each` lists every question. It uses a scratch database, and measures an older checkout when that checkout's `src` is in `PYTHONPATH`. Run it before and after a change to `store/search.py`; the exact-word questions must not get worse.
- **Baseline:** T083 and the [load test](#load-test) are run on current `main` before any optimisation. The results are committed (with the commit, date and machine) and reported to the owner.
- **Before/after rule:** every M10 optimisation PR ([T101](../tasks/T101-worker-priority-chunked-ocr.md), [T084](../tasks/T084-compact-page-text.md) to [T087](../tasks/T087-mcp-prompts.md)) reruns the benchmark and the load test. The PR includes before/after tables against the baseline and updates the committed results. Final coverage must stay 100%. T087's PR ends with a summary comparing the full baseline with the end result.

## Load test

Built in M10 ([T102](../tasks/T102-concurrency-load-test.md), [P10](../prd/P10-file-reading-quality.md) R14, [D14](../tdr/D14-compact-complete-file-reading.md#worker-autoscale-plan)). The script is `tests/benchmark/load.py`. The full run uses 20 students, 4 courses of 18 files and fake CMS delays of 0.3 s per response and 2.3 s per login ([D11](../tdr/D11-hosting-region-and-provider.md)). CI runs only a 3-student check ([T102](../tasks/T102-concurrency-load-test.md) Q1–Q4).

```bash
# The full run, about 5 minutes; needs the dev Postgres (dev-setup.md)
DATABASE_URL=postgresql://<user>:<password>@localhost:5432/<db> uv run python tests/benchmark/load.py

# Add the run to the T102 section of docs/engineering/reading-benchmark.md, newest first,
# and keep every call made in a JSON file
uv run python tests/benchmark/load.py --write --json /tmp/load.json

# The CI check by hand: 3 students, small files
uv run pytest tests/integration/test_load_benchmark.py
```

- **Where to run it:** on a GitHub-hosted runner, or on a runner and your PC. Don't decide anything from Docker Desktop alone. This holds for every load test, also one with its own script.
  - **Why:** Docker Desktop makes work spread over many threads look much slower than it is. The same code with 200 students and 0.5 CPU had a median total wait of 91 to 96 s there and 44.5 s on a runner with the same CPU model ([T162](../tasks/T162-web-on-one-core.md)).
  - **How:** push a temporary branch with a workflow that runs on that branch only, with `permissions: contents: read` and no secrets. Run the production image with the limits of production (`--cpus 0.5 --memory 1g` for `web`). Runners have different CPUs, so run both versions in turn inside one job and note the CPU model. Delete the branch afterwards.
- **Setup:** one `web` and one `worker` process, as in production ([D15](../tdr/D15-azure-container-apps-hosting.md#scale-and-sizing)), and the driver in the script's own process.
  - The script creates a throwaway database `<db>_load`, migrates it and drops it at the end, so the `DATABASE_URL` user needs `CREATEDB`. Files go to a temporary folder.
  - The web process is the hosted server (`create_hosted_server`) with a `FakeCms` per student (`fake.student01` to `fake.student20`) and one for the warm-up account. Bearer tokens are fixed per student, so there is no OAuth login.
  - The real limits stay on: the 5 requests/s global CMS cap, the per-user limit and the 20-second extraction wait. The worker is the real `mcp-giu worker` loop.
  - It **never contacts the real CMS**. All three processes refuse every name lookup and connection that isn't this machine and count the attempts; the report's last row must be 0.
- **Scenario** (`tests/benchmark/load_scenario.py`), the same for the same `--seed`:
  - Each course has 18 synthetic files, 3 a week: 2 scanned PDFs (images only, so they need OCR), then PDFs, PowerPoints, Word files, long PDFs, Excel sheets and ZIPs in turn.
  - Before the measured run, a warm-up account reads the last 4 files of each course, so they are cached. It isn't measured.
  - Each student takes 2 courses (so courses are shared) and arrives at a random time within `--spread` seconds. They call `list_courses`, `get_course` for both courses and then read 3 files, with a pause of 1–5 s before each call. About half the reads are cached; the first-time reads take each course's files once, scanned PDFs first.
  - Readers follow each footer's `Next:` call until "End of file". A `still_processing` answer is retried after 5 s, the same call it names (the message gives no wait time). A partial read ([T101](../tasks/T101-worker-priority-chunked-ocr.md)) ends in "End of file, but … still being read"; its call is read again every 5 s until no page is still in OCR.
  - The web process keeps idle connections for 60 s instead of uvicorn's default 5 s. At 5 s, a busy server can close a connection just as a student reuses it after a 5-second wait, and the driver fails with `httpx` `ReadError`.
- **Options:** `--students`, `--courses`, `--files-per-course`, `--reads`, `--spread`, `--seed`, `--scanned-pages`, `--long-pages`, `--cms-delay`, `--login-delay`, `--workers`. The defaults are the full run.
  - `--budget shared` (the default) gives `web` the shared Postgres budget, as in production ([T116](../tasks/T116-shared-rate-budget.md)); `--budget in-process` gives it the old in-process cap.
  - `--background` also starts a `notifier` process that takes background CMS slots from the shared budget as fast as it gives them, without sending anything. A trigger in the throwaway database logs every slot by the Postgres clock, so the report shows the most slots in any one second (live, background, all) and the shortest time any cap + 1 slots in a row spanned (under 1 s would mean the cap was passed).
  - *Taking a CMS slot* is what the cap costs a request, the wait for a slot aside: for the shared budget, its database round trips.
- **Reading the numbers** (times in seconds):
  - *Cached read calls* and *First-time read calls*: every `read_file` call, including footer and retry calls. A first-time call that waits the full 20 s and answers `still_processing` counts too.
  - *Other calls*: `list_courses` and `get_course`. The first call of each student includes its CMS login.
  - *First-time file: first call until readable*: from a student's first call for a file until a call returned its text. *…until the full text*: until the last chunk was read with no page still in OCR.
  - *Partial answers read again*: reads that ended in "still being read", or still listed pages in OCR, and were read again.
  - *Job queue wait* and *run*, by kind (`extract`, `ocr`, …), from the `jobs` table: queued to claimed, and claimed to done.
  - *Time until every file read is `ready`*, and *until the job queue is empty*: from the start of the students' run.
  - *CMS requests*: every request the fake CMS answered, NTLM handshake legs included; *fresh logins* in brackets. The cap rows count the requests that went through the global cap (the handshake legs don't): how many waited and how long, and how many it refused.
  - *CPU*: percent of one core, summed over the process and its children, so it can pass 100. *Memory*: resident memory of the same. Both are sampled each second.
  - It prints numbers only: no file text, titles, course names or credentials.
- **When:** in the baseline, then in every M10 optimisation PR with a before/after table. CI runs the 3-student check that the run completes, stays on this machine, makes the planned calls in order and reports numbers only, with no time thresholds. The full run is manual (*Where to run it* above).

## Real-world reading check

A manual check of how an assistant reads real course files: lectures, labs, assignments and sheets. The owner runs it on their own machine with their own CMS account. **Its record never goes in the repository**: real course content, names and answers stay on the owner's machine. PRs report numbers only, with course names replaced ("Course A").

When: once on the baseline, then after each M10 optimisation PR lands ([T101](../tasks/T101-worker-priority-chunked-ocr.md), [T084](../tasks/T084-compact-page-text.md) to [T087](../tasks/T087-mcp-prompts.md)), and again after a deployment if wanted.

Setup:

- Server: the local dev server (`mcp-giu stdio`, [dev-setup](dev-setup.md#stdio-dev-mode)) or the production server. Write down which, and the commit or release it runs.
- The same client and model every time, and a new chat for each prompt.
- A course with at least 10 lecture files and some labs or sheets. Run each prompt twice when you want to see a cold and a warm cache (the first run downloads and extracts files).

Prompts, the same wording every time:

1. "Summarize all the materials of <course>." (for example the Machine Learning course)
2. "Explain lecture 4 of <course>."
3. "Explain lab 2 of <course>."
4. After [T087](../tasks/T087-mcp-prompts.md): the `summarize_course` prompt with `depth: standard` for the same course.

Record for each run:

| Field | How |
|---|---|
| Date, server (local or production), commit, client and model | By hand |
| Wall time | From sending the prompt to the end of the last reply (including any "continue" replies) |
| Tool calls | Count by tool name, from the client's tool-call list, and the number of `still_processing` answers |
| Pages read vs total | Per file, from the `read_file` footers (pages returned against the file's total) |
| Answer length | Words in the answer, and the number of files with their own section |
| Coverage line | The answer's "Read N/M files" line (after T087), checked against the course |
| Cache | Cold or warm |

A run passes the [P10](../prd/P10-file-reading-quality.md) goals when:

- every file was read to "End of file";
- the summary has one section per file, of about the expected length;
- the coverage line matches the course;
- wall time and tool calls are no worse than the baseline.

### Course loading

`tests/benchmark/course_loading.py` ([T163](../tasks/T163-load-course-on-open.md)) measures what a student gets after opening a course with no file read, against a slow fake CMS. It needs `DATABASE_URL`, and a worker that is already running on the same database and file store. The fake CMS is set to bursts from the production logs: 0.15 s per response, 10 MB/s, 2.3 s per login.

- `one FOLDER`: one student and the files of `FOLDER` as a course. Seconds to the first reply, all files downloaded, all text searchable and the text of pictures; an answer from an unread file; the right page in the first 1, 3 and 10 hits; the student's own calls while the course loads.
- `prepare`, `web` and `crowd`: 50 students who open 10 courses of 30 files at the same moment, each process on its own so that each can have production's limits. Waits, failures and database connections.

It works on older checkouts too, where it calls `sync` again and again as the replies say. Its questions are the rarest words of sampled pages, so they show whether the page can be found, not how a student asks. Real course files stay outside the repo: the output has numbers only. As with the other load tests, decide from a GitHub runner, or a runner and a PC. Results are in [T163](../tasks/T163-load-course-on-open.md).

## CI

- GitHub Actions on every PR and on `main`: [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml).
- Jobs:
  - **Lint, format and type check:** `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy` (strict). Their settings are in `pyproject.toml`, so the same commands give the same result locally ([dev-setup](dev-setup.md#workflow)). `ruff format` also checks Python code blocks inside Markdown files. Before installing anything, the job runs `scripts/check_lockfile_registries.py`, which fails if `uv.lock` or `site/package-lock.json` downloads a package from anywhere but PyPI or the npm registry ([T152](../tasks/T152-small-fixes.md)).
  - **Tests with Postgres:** `uv run alembic upgrade head` on the empty Postgres 18 service container, then `uv run pytest`; `DATABASE_URL` points at it. The integration fixture `migrated_engine` applies the migrations again, so the tests also check that this changes nothing.
    - The tests run in three parts at the same time, each on its own runner with its own Postgres: the two benchmarks, `tests/unit` with `test_reextract.py`, and everything else ([T161](../tasks/T161-faster-ci-tests.md)). `Tests with Postgres` is the job after them, and it passes only if every part passed. A new test file needs no change here: outside `tests/unit` it runs in "everything else". To move a file to another part, name it there and ignore it in "everything else".
  - **Docker image and tests inside it:** builds the image, checks LibreOffice, and runs `uv run pytest` inside the image without network. Extractor and renderer tests run here. `REQUIRE_LIBREOFFICE=1` makes the LibreOffice tests fail instead of skipping when `soffice` is missing; elsewhere they skip.
- The workflow uploads no artifacts and uses no Actions cache.
- A secret scan runs in CI (proposed), in addition to the [pre-PR security check](../../.github/skills/pre-pr-security-check/SKILL.md).

## Definition of done for a change

- New parser or tool: fixtures and tests as above, including a `layout_changed` case.
- New CMS request: an allow-list test.
- New per-user data: an isolation test.
- New log line: no secret, checked by the log test.
- Docs updated ([AGENTS.md](../../AGENTS.md)).
