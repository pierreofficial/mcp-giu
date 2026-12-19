---
id: T049
title: sync tool
status: Ready
milestone: M5
related_prds: [P05]
related_decisions: [D09]
depends_on: [T029, T043]
pr: ""
issue: 50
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
4. If the CMS session expires mid-sync, stop, save the sync position for the user, and resume on the student's next tool call (Q1). Never keep the vault key to continue in the background. Add the migration for `sync_state` ([data-model](../engineering/data-model.md#sync_state)).
5. Progress output says when sync is paused until the next call.

## Acceptance criteria

- [ ] `sync` returns progress, and a second call shows it advancing (test).
- [ ] After sync, a phrase in a synced file is found by `search`.
- [ ] The rate limiter is respected (test).
- [ ] A session expiry mid-sync saves the position, and the next tool call resumes from it (fake CMS test).
- [ ] No vault key or NT hash is kept after the request that started or resumed the sync ends (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The vault key is only in the student's token, so after the CMS session expires mid-sync the server can't log in again until the next request. What happens then, and how is it reported? ([P05](../prd/P05-search-and-sync.md#open-questions)) | Answered | Stop and save the sync position, then resume on the student's next tool call. Never keep a key around to continue in the background. (2026-12-19) |
