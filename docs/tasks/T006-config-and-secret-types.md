---
id: T006
title: Configuration and secret types
status: In Progress
milestone: M1
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T001]
pr: ""
issue: 7
---

# T006: Configuration and secret types

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: logging rules](../engineering/security.md#logging-rules), [dev-setup: environment variables](../engineering/dev-setup.md#environment-variables)  
**Depends on:** [T001](T001-project-skeleton.md)

## What

Load settings from environment variables, and wrap every secret value (password, NT hash, keys, tokens) in a type whose `str`/`repr` prints `***`.

## Why

Dev mode reads one account from env vars, and secrets must never appear in logs, errors or tracebacks ([security](../engineering/security.md#logging-rules)).

## How

1. Add a settings module that reads the dev credentials and `DATABASE_URL` from the environment: `GIU_USERNAME` and `GIU_PASSWORD` (Q1).
2. Add a secret wrapper type with a method to get the real value and a `repr`/`str` of `***`.
3. Use the wrapper for the password from the first line that reads it.
4. Update [dev-setup](../engineering/dev-setup.md#environment-variables) and mark the variable names as confirmed.

## Acceptance criteria

- [ ] Settings load from environment variables.
- [ ] `str()`, `repr()`, f-strings and logging of a secret show `***` (tested).
- [ ] Missing required variables give a clear error that doesn't print other values.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Confirm the dev credential variable names `GIU_USERNAME` and `GIU_PASSWORD`. They come from the feasibility probe script and are marked proposed in dev-setup. | Answered | Confirmed: `GIU_USERNAME` and `GIU_PASSWORD`. (2026-12-19) |
