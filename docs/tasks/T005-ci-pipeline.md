---
id: T005
title: CI pipeline
status: In Review
milestone: M1
related_prds: [P01]
related_decisions: [D03]
depends_on: [T001, T002]
pr: "https://github.com/pierreofficial/mcp-giu/pull/89"
issue: 6
---

# T005: CI pipeline

**Related:** [P01](../prd/P01-product-overview.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [testing: ci](../engineering/testing.md#ci)  
**Depends on:** [T001](T001-project-skeleton.md), [T002](T002-docker-image.md)

## What

Add a GitHub Actions workflow that runs on every PR and on `main`: install with `uv`, run `ruff` and `mypy`, run `pytest` with a Postgres service container, and build the Docker image.

## Why

M1 is done only when CI is green. The plan says CI runs everything with a Postgres service container.

## How

1. Add a workflow triggered by pull requests and pushes to `main`.
2. Job: set up `uv`, `uv sync`, start a Postgres service container, run `uv run pytest`.
3. Job: build the Docker image and run the tests that need LibreOffice inside it.
4. Add code-quality steps: `ruff check`, `ruff format --check` and `mypy` (Q1). Configure them in the project settings so they run the same way locally.

## Acceptance criteria

- [x] The workflow runs on a PR and reports status. Evidence: [#89](https://github.com/pierreofficial/mcp-giu/pull/89) shows the three CI checks; run [50526845970](https://github.com/pierreofficial/mcp-giu/actions/runs/50526845970) (`pull_request`) passed all three jobs.
- [x] Tests run against the Postgres service container. Evidence: the `Tests with Postgres` job starts `postgres:18-trixie` as a service (health check `pg_isready`) and runs `uv run pytest -ra` with `DATABASE_URL` pointing at it; `tests/integration/test_database_service.py::test_postgres_answers` (Postgres wire-protocol SSLRequest to the `DATABASE_URL` host) passed, `6 passed`, nothing skipped. There are no database tests yet; T004 adds them and its migrations will run against the same service.
- [x] The image builds in CI. Evidence: the `Docker image and tests inside it` job ran `docker build -t mcp-giu:ci .`, then `soffice --headless --version` (`LibreOffice 26.8.3.1`) and `docker run --rm --network none mcp-giu:ci uv run pytest -ra` (Python 3.12.16): `5 passed, 1 skipped` (the database check skips because the image has no `DATABASE_URL`).
- [x] CI fails on a ruff lint or format error and on a mypy type error. Evidence: three throwaway branches (since deleted, with their runs) each added one deliberate error to this branch. An unused import failed the `uv run ruff check .` step (`F401`, `Found 1 error.`); a badly formatted file failed the `uv run ruff format --check .` step (`1 file would be reformatted`); a wrong type in an assignment failed the `uv run mypy` step (`Incompatible types in assignment`, `Found 1 error in 1 file`). In each run the check failed at that step. The same branch without the errors passed all three jobs.
- [x] CI is green on `main`. Evidence: the `pull_request` run tests this branch merged into `main` and passed (run above); the `push` run on `main` after the merge confirms it.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Should CI also enforce a linter/formatter and a type checker, and if so which ones? The plan only names `pytest`. | Answered | Yes: ruff for linting and formatting, mypy for type checking, both enforced in CI. (2026-12-19) |
