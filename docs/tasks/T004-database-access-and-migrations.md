---
id: T004
title: Database access and migrations
status: In Review
milestone: M1
related_prds: [P05]
related_decisions: [D03, D05]
depends_on: [T003]
pr: "https://github.com/pierreofficial/mcp-giu/pull/92"
issue: 5
---

# T004: Database access and migrations

**Related:** [P05](../prd/P05-search-and-sync.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D05](../tdr/D05-postgres-storage-and-search.md)  
**Engineering:** [data-model](../engineering/data-model.md), [testing: ci](../engineering/testing.md#ci)  
**Depends on:** [T003](T003-docker-compose-dev.md)

## What

Set up how the app talks to Postgres and how the schema changes: SQLAlchemy Core (not the ORM) with the psycopg 3 driver, and Alembic for migrations, with an empty first migration that runs in dev and CI.

## Why

Every storage task (jobs, file cache, per-user cache, vault) adds tables through migrations ([data-model](../engineering/data-model.md)). [D03](../tdr/D03-python-fastmcp-streamable-http.md) and [D05](../tdr/D05-postgres-storage-and-search.md) record the choice: SQLAlchemy Core with psycopg 3, and Alembic.

## How

1. Add SQLAlchemy Core with the psycopg 3 driver (Q1) and Alembic (Q2). Don't define ORM models.
2. Read `DATABASE_URL` from settings ([T006](T006-config-and-secret-types.md)).
3. Add an empty first migration and a command to apply migrations; document it in [dev-setup](../engineering/dev-setup.md).
4. Apply migrations in the test setup so tests run against a migrated database.
5. If the setup has to differ from [D03](../tdr/D03-python-fastmcp-streamable-http.md) or [D05](../tdr/D05-postgres-storage-and-search.md), stop and ask; a change needs a new decision doc ([write-prd-tdr skill](../../.github/skills/write-prd-tdr/SKILL.md)).

## Acceptance criteria

- [x] Migrations apply on an empty database in docker compose and in CI. Evidence: on a GitHub-hosted `ubuntu-latest` runner (run 50529019645, branch since deleted), the CI `Tests with Postgres` steps (`uv sync --locked`, then `uv run alembic upgrade head` on the empty `postgres:18-trixie` service, Postgres 18.7) applied revision `0001`, and `uv run alembic current` printed `0001 (head)`. In the same run, `docker compose up -d --build` with a `.env` from `.env.example` started Postgres, the `migrate` service and then `app`: `migrate` (`alembic upgrade head`) and `app` both exited 0, and `select version_num from alembic_version` returned `0001`. The same migrate step is now in `.github/workflows/ci.yml`. Locally (Python 3.12, `postgres:18-trixie` container) `alembic upgrade head` gave the same result.
- [x] Applying twice is a no-op. Evidence: in CI a second `uv run alembic upgrade head` succeeded and `test_upgrading_again_is_a_no_op` passed (it applies the migrations again through `upgrade_to_head` and compares the table list and the `alembic_version` rows before and after). In compose, `docker compose run --rm migrate` a second time exited 0; the table list was unchanged (`public.alembic_version` only) and `alembic_version` still held one row.
- [x] Tests connect to the migrated test database. Evidence: the session fixture `migrated_engine` (`tests/integration/conftest.py`) builds the engine from `DATABASE_URL` and applies the migrations before the tests run; `test_database_is_migrated_to_head` checks that the current revision equals the script head. `uv run pytest -ra -v` in CI: `153 passed`, nothing skipped. Without `DATABASE_URL` (inside the image, no network) the database tests skip: `148 passed, 5 skipped`.
- [x] Database access goes through SQLAlchemy Core with psycopg 3, and the migration is an Alembic revision. Evidence: `giu_cms_mcp.store.db.create_engine()` builds a SQLAlchemy Core engine with the `postgresql+psycopg` driver (SQLAlchemy 2.1.10, psycopg 3.3.10); no ORM is used. `test_url_uses_psycopg3` covers `postgresql://`, `postgres://` and `postgresql+psycopg://` URLs, and `test_connection_uses_psycopg3` checks that the live connection is a `psycopg.Connection`. The migration is the Alembic revision `0001` in `src/giu_cms_mcp/store/migrations/versions/`; `test_migrations_have_one_head` and `test_offline_upgrade_prints_sql` check the script directory. `ruff check`, `ruff format --check` and `mypy` (strict) are clean.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which Postgres driver, and ORM or plain SQL? ([D03](../tdr/D03-python-fastmcp-streamable-http.md) open point, to decide in M1.) | Answered | SQLAlchemy Core (not the ORM) with the psycopg 3 driver. (2026-12-19) |
| Q2 | Which migration tool? ([D05](../tdr/D05-postgres-storage-and-search.md) open point, to decide in M1.) | Answered | Alembic. (2026-12-19) |
