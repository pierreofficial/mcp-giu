---
id: T005
title: CI pipeline
status: In Progress
milestone: M1
related_prds: [P01]
related_decisions: [D03]
depends_on: [T001, T002]
pr: ""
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

- [ ] The workflow runs on a PR and reports status.
- [ ] Tests run against the Postgres service container.
- [ ] The image builds in CI.
- [ ] CI fails on a ruff lint or format error and on a mypy type error.
- [ ] CI is green on `main`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Should CI also enforce a linter/formatter and a type checker, and if so which ones? The plan only names `pytest`. | Answered | Yes: ruff for linting and formatting, mypy for type checking, both enforced in CI. (2026-12-19) |
