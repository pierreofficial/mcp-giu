---
id: T006
title: Configuration and secret types
status: In Review
milestone: M1
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T001]
pr: "https://github.com/pierreofficial/mcp-giu/pull/87"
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

- [x] Settings load from environment variables. Evidence: `test_load_settings_reads_environment` (from a mapping) and `test_load_settings_defaults_to_process_environment` (from `os.environ`); `test_secrets_are_wrapped_from_the_first_read` checks that `DATABASE_URL`, `GIU_USERNAME` and `GIU_PASSWORD` are `Secret`s straight from the loader.
- [x] `str()`, `repr()`, f-strings and logging of a secret show `***` (tested). Evidence: `test_secret_str_repr_and_format_show_stars` (`str`, `repr`, f-strings with `!r`/`!s`/format spec, `%`, `.format`, inside lists and dicts), `test_secret_logging_shows_stars` (`%s`/`%r` arguments, the secret as the message, inside a dict, and an exception message logged with `logger.exception`; the fake value never appears in `caplog.text`) and `test_secret_traceback_locals_show_stars` (traceback with `capture_locals=True`).
- [x] Missing required variables give a clear error that doesn't print other values. Evidence: `test_missing_database_url_names_it_and_prints_no_value` (unset and empty `DATABASE_URL`; the `ConfigError` names it and contains none of the other fake values, and has no chained exception), `test_dev_credentials_are_optional_until_needed` and `test_missing_dev_password_names_only_it_and_prints_no_value`. Full suite: `uv sync --locked; uv run pytest -v` on a GitHub-hosted `ubuntu-latest` runner (CPython 3.12.16): `15 passed`; `ruff format --check`, `ruff check` and `mypy --strict src/giu_cms_mcp/config.py` clean.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Confirm the dev credential variable names `GIU_USERNAME` and `GIU_PASSWORD`. They come from the feasibility probe script and are marked proposed in dev-setup. | Answered | Confirmed: `GIU_USERNAME` and `GIU_PASSWORD`. (2026-12-19) |
