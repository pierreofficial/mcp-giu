---
id: T003
title: docker compose for development
status: In Review
milestone: M1
related_prds: [P01]
related_decisions: [D05]
depends_on: [T002]
pr: "https://github.com/pierreofficial/mcp-giu/pull/88"
issue: 4
---

# T003: docker compose for development

**Related:** [P01](../prd/P01-product-overview.md), [D05](../tdr/D05-postgres-storage-and-search.md)  
**Engineering:** [dev-setup](../engineering/dev-setup.md), [operations: environments](../engineering/operations.md#environments)  
**Depends on:** [T002](T002-docker-image.md)

## What

Add a `docker compose` file that starts the app image and Postgres for local development.

## Why

The plan's dev environment is Docker Desktop with `docker compose` (app + Postgres), and dev mode runs the same Postgres as production ([D05](../tdr/D05-postgres-storage-and-search.md)).

## How

1. Add a compose file with a `postgres` service (named volume for data) and an `app` service built from the image.
2. Pass `DATABASE_URL` and the dev credentials to the app from a local, git-ignored `.env` file.
3. Document `docker compose up -d` and teardown in [dev-setup](../engineering/dev-setup.md).

## Acceptance criteria

- [x] `docker compose up -d` starts Postgres and the app on Docker Desktop for Windows. Evidence: on Docker Desktop for Windows (engine 29.10.1, linux/amd64, Compose v5.8.1), `docker compose up -d` with a `.env` copied from `.env.example` created the `pgdata` volume and network, Postgres reported `Up (healthy)` on `127.0.0.1:5432`, and the app started after it; `docker compose logs app` printed `mcp-giu web: not implemented yet` and the app exited 0, because the web entry is a stub until T051. The app image was built on a GitHub-hosted runner and loaded into Docker Desktop, because this machine cannot reach files.pythonhosted.org for `uv sync`. On the runner (`ubuntu-latest`, Docker 29.4.2, Compose v5.1.3), `docker compose up -d` built the image and started both services the same way, without trying to pull the app image.
- [x] The app can connect to Postgres using `DATABASE_URL`. Evidence: `docker compose run --rm app uv run --with 'psycopg[binary]' python -` connected with `os.environ["DATABASE_URL"]` (host `postgres`), returned `('giu', 'giu', '18.7 (Debian 18.7-1.pgdg13+5)')`, and created and filled a probe table. After `docker compose down` and `up -d`, the row was still there (named volume); `docker compose down -v` removed it. Same result on Docker Desktop for Windows and on the runner. The driver was added only for this check; the real one comes with T004.
- [x] No credentials are written in the compose file. Evidence: `docker-compose.yml` holds only `${...}` references to the git-ignored `.env`; `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` are required (`${VAR:?...}`), so `docker compose config` without `.env` fails with `set POSTGRES_USER in .env (see .env.example)`. `.env.example` is committed with empty secret values; `git check-ignore` confirms `.env` and `.env.local` are ignored and `.env.example` is not.

## Blockers

None.

## Open questions

None.
