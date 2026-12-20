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
- The rate limiter tests (`tests/unit/test_rate_limiter.py`) pass `RateLimiter(clock=...)` a fake clock, so they check the burst and the per-minute limit without sleeping.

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

## CI

- GitHub Actions on every PR and on `main`: [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml).
- Jobs:
  - **Lint, format and type check:** `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy` (strict). Their settings are in `pyproject.toml`, so the same commands give the same result locally ([dev-setup](dev-setup.md#workflow)). `ruff format` also checks Python code blocks inside Markdown files.
  - **Tests with Postgres:** `uv run alembic upgrade head` on the empty Postgres 18 service container, then `uv run pytest`; `DATABASE_URL` points at it. The integration fixture `migrated_engine` applies the migrations again, so the tests also check that this changes nothing.
  - **Docker image and tests inside it:** builds the image, checks LibreOffice, and runs `uv run pytest` inside the image without network. Extractor and renderer tests run here. `REQUIRE_LIBREOFFICE=1` makes the LibreOffice tests fail instead of skipping when `soffice` is missing; elsewhere they skip.
- The workflow uploads no artifacts and uses no Actions cache.
- A secret scan runs in CI (proposed), in addition to the [pre-PR security check](../../.github/skills/pre-pr-security-check/SKILL.md).

## Definition of done for a change

- New parser or tool: fixtures and tests as above, including a `layout_changed` case.
- New CMS request: an allow-list test.
- New per-user data: an isolation test.
- New log line: no secret, checked by the log test.
- Docs updated ([AGENTS.md](../../AGENTS.md)).
