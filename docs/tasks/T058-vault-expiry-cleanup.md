---
id: T058
title: 90-day vault expiry
status: Done
milestone: M6
related_prds: [P07]
related_decisions: [D04]
depends_on: [T054]
pr: "https://github.com/pierreofficial/mcp-giu/pull/135"
issue: 59
---

# T058: 90-day vault expiry

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T054](T054-nt-hash-vault.md)

## What

A scheduled cleanup deletes vault entries (and their tokens) unused for 90 days.

## Why

The plan sets a 90-day expiry matching the refresh-token lifetime ([P07](../prd/P07-student-login-and-onboarding.md) R12).

## How

1. Run the cleanup periodically in the worker (it touches only database rows, no credentials are decrypted).
2. Delete by `last_used_at` older than 90 days.

## Acceptance criteria

- [x] An entry unused for 90 days is deleted; a recent one isn't (fake clock test). Evidence: `tests/integration/test_worker_retention.py::test_worker_deletes_connections_unused_for_90_days_and_keeps_recent_ones` runs the worker loop (`worker.loop.run`, as `mcp-giu worker` does) with a fake clock: the student whose connection was last used 90 days and an hour ago is deleted with their vault entry, the one used a day ago stays, and the log holds only the count. `test_sweep_runs_once_per_interval_on_the_clock` moves the fake clock: the sweep runs at most once an hour and deletes an entry at the first sweep after it reaches 90 days. `test_workers_sweeping_at_the_same_time_delete_each_connection_once` runs two workers' sweeps at once, and `test_a_failed_sweep_does_not_stop_the_worker` checks a failure is logged by type only and jobs keep running.

## Blockers

None.

## Open questions

None.
