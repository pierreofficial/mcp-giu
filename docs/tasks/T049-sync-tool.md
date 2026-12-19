---
id: T049
title: sync tool
status: Blocked
milestone: M5
related_prds: [P05]
related_decisions: [D09]
depends_on: [T029, T043]
pr: ""
---

# T049: sync tool

**Related:** [P05](../prd/P05-search-and-sync.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [data-model: jobs](../engineering/data-model.md#jobs)  
**Depends on:** [T029](T029-file-download-in-web.md), [T043](T043-full-text-index.md)

## What

Add `sync(course?, season?, include_files?)`: pre-fetch course pages and optionally download files so `search` covers everything, as background work, returning progress.

## Why

Search only covers what has been fetched ([P05](../prd/P05-search-and-sync.md)).

## How

1. Fetch course pages (respecting the rate limiter) and index them.
2. With `include_files`, download files in the web process and queue extraction jobs.
3. Progress is computed from `files` and `jobs` for the user's accessible files.
4. Handle a CMS session that expires mid-sync as decided in Q1.

## Acceptance criteria

- [ ] `sync` returns progress, and a second call shows it advancing (test).
- [ ] After sync, a phrase in a synced file is found by `search`.
- [ ] The rate limiter is respected (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The vault key is only in the student's token, so after the CMS session expires mid-sync the server can't log in again until the next request. What happens then, and how is it reported? ([P05](../prd/P05-search-and-sync.md#open-questions)) | Open | |
