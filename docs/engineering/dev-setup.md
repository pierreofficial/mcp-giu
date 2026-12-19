# Dev setup

> **Status: target workflow, to be filled in during M1.** Nothing here runs yet; there is no code in the repository. When M1 lands, replace the planned commands with the real ones and remove this note.

## Prerequisites

| Tool | Why |
|---|---|
| Docker Desktop (Windows, with WSL 2) or Docker Engine | Runs Postgres and the app image (LibreOffice and Tesseract live in the image) |
| `uv` | Python 3.12 and dependency management. Planned libraries include SQLAlchemy Core with psycopg 3 and Alembic for migrations ([T004](../tasks/T004-database-access-and-migrations.md)); ruff and mypy for checks ([T005](../tasks/T005-ci-pipeline.md)) |
| Git and GitHub CLI (`gh`) | Branches and PRs |
| An MCP client for manual testing | Claude Desktop or VS Code (stdio dev mode); later, Claude web against staging |

## Planned workflow

```powershell
# Clone and enter the repo
gh repo clone pierreofficial/mcp-giu
cd mcp-giu

# Planned: install dependencies
uv sync

# Planned: start Postgres (and the app image) for development
docker compose up -d

# Planned: apply database migrations
uv run alembic upgrade head

# Planned: lint, format check and type check (the same checks CI enforces)
uv run ruff check .
uv run ruff format --check .
uv run mypy .

# Planned: run the tests
uv run pytest

# Planned: run the server in stdio dev mode (one account from env vars)
uv run mcp-giu --stdio
```

Command and entry-point names are placeholders until M1.

## Environment variables

Names are decided ([T006](../tasks/T006-config-and-secret-types.md)); more may be added in M1. The developer's CMS credentials are read from the environment in dev mode only ([P07](../prd/P07-student-login-and-onboarding.md) R14).

| Variable | Used by | Notes |
|---|---|---|
| `GIU_USERNAME` | Dev mode, live smoke test | Your CMS username. Never commit, never print |
| `GIU_PASSWORD` | Dev mode, live smoke test | Your CMS password. Never commit, never print |
| `GIU_LIVE` | Tests | `1` enables the opt-in live smoke test ([testing](testing.md#live-smoke-test)) |
| `DATABASE_URL` | All | Points at the compose Postgres in dev |

- Keep them in a local `.env` file that is git-ignored, or in your shell session. Never in the repository.
- Server secrets for hosted mode (signing keys, HMAC key) get their own variables in M6; in staging and production they come from the provider's secret store.

## Rules while developing

- Dev mode is stdio only and is never exposed on a network.
- Never paste real CMS HTML, names or messages into fixtures, issues, PRs or logs ([testing](testing.md#fixtures)).
- Live CMS calls follow the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md).
- Before every PR, run the [pre-PR security check](../../.github/skills/pre-pr-security-check/SKILL.md).
