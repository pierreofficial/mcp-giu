---
id: T003
title: docker compose for development
status: In Progress
milestone: M1
related_prds: [P01]
related_decisions: [D05]
depends_on: [T002]
pr: ""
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

- [ ] `docker compose up -d` starts Postgres and the app on Docker Desktop for Windows.
- [ ] The app can connect to Postgres using `DATABASE_URL`.
- [ ] No credentials are written in the compose file.

## Blockers

None.

## Open questions

None.
