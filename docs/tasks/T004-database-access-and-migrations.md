---
id: T004
title: Database access and migrations
status: Blocked
milestone: M1
related_prds: [P05]
related_decisions: [D03, D05]
depends_on: [T003]
pr: ""
---

# T004: Database access and migrations

**Related:** [P05](../prd/P05-search-and-sync.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D05](../tdr/D05-postgres-storage-and-search.md)  
**Engineering:** [data-model](../engineering/data-model.md), [testing: ci](../engineering/testing.md#ci)  
**Depends on:** [T003](T003-docker-compose-dev.md)

## What

Set up how the app talks to Postgres and how the schema changes: the driver (and ORM or plain SQL) and the migration tool, with an empty first migration that runs in dev and CI.

## Why

Every storage task (jobs, file cache, per-user cache, vault) adds tables through migrations ([data-model](../engineering/data-model.md)). [D03](../tdr/D03-python-fastmcp-streamable-http.md) and [D05](../tdr/D05-postgres-storage-and-search.md) leave the driver, ORM and migration tool to be decided in M1.

## How

1. Add the driver and migration tool decided in Q1 and Q2.
2. Read `DATABASE_URL` from settings ([T006](T006-config-and-secret-types.md)).
3. Add an empty first migration and a command to apply migrations; document it in [dev-setup](../engineering/dev-setup.md).
4. Apply migrations in the test setup so tests run against a migrated database.
5. If the choice isn't obvious, record it as a new decision doc with the [write-prd-tdr skill](../../.github/skills/write-prd-tdr/SKILL.md).

## Acceptance criteria

- [ ] Migrations apply on an empty database in docker compose and in CI.
- [ ] Applying twice is a no-op.
- [ ] Tests connect to the migrated test database.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which Postgres driver, and ORM or plain SQL? ([D03](../tdr/D03-python-fastmcp-streamable-http.md) open point, to decide in M1.) | Open | |
| Q2 | Which migration tool? ([D05](../tdr/D05-postgres-storage-and-search.md) open point, to decide in M1.) | Open | |
