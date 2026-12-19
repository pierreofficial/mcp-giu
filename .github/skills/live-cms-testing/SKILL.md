---
name: live-cms-testing
description: Use whenever code or a manual check will make real requests to the GIU CMS (cms.giu-uni.de) with the developer's own account — the opt-in live smoke test (GIU_LIVE=1), checking a parser against the real page, or exploring a page or PageMethod response. Covers credentials handling, read-only requests, no retries on 401, politeness, and never saving real HTML or personal data.
---

# Testing against the live CMS

The live CMS holds real students' data and the developer's real university account. A mistake here can lock the account university-wide, mark content as seen, or leak other students' data into a public repository. Read [security](../../../docs/engineering/security.md) and [cms-reference](../../../docs/engineering/cms-reference.md#allowed-and-blocked-requests) first.

## Before you start

1. **Credentials come from environment variables only** (`GIU_USERNAME`, `GIU_PASSWORD`; proposed names, see [dev-setup](../../../docs/engineering/dev-setup.md)).
   - Never print, echo, log or `repr` them. Don't run commands that show the environment (`env`, `Get-ChildItem env:`, `set`).
   - Never write them to a file in the repo, a fixture, a test, a commit, a PR, an issue or a chat message.
   - Don't open any local credentials file to "check" it.
2. **Confirm the password is current.** If you're not sure, stop and ask. A wrong password risks an AD lockout.
3. **Enable live mode explicitly:** `GIU_LIVE=1`. Live tests are skipped otherwise and never run in CI.

## While testing

- **Read-only, through the client.** Use the project's CMS client so the allow-list, rate limiter and no-retry rule apply. Don't hand-craft requests with `curl` or a browser script that bypass the allow-list.
- **Allowed:** GET `/apps/student/*.aspx`, GET `/Uploads/...`, and the chat's `GetallPosts` / `getolderposts` POSTs. **Never:** `Goajax2` (rating), `senddata1` (mark seen), `DeleteaPost`, SignalR, any form postback, or anything else.
- **Never retry a 401.** On a 401, stop the whole run and report it. Don't loop, don't "try again once".
- **Be polite:** a handful of requests per run, spaced out, using the rate limiter. Reuse one session. Don't crawl every course or download every file.
- Prefer one representative course and season over many.

## What you may keep

| May keep | Never keep |
|---|---|
| Structural notes: element IDs, classes, nesting, URL patterns, PageMethod names and response shape | Saved HTML or JSON from the live CMS, even "cleaned" |
| Course IDs, season IDs, counts ("12 items in week 3") | Names of students, TAs or instructors; student IDs; message text; announcement text; file contents |
| A pass/fail result and timing | Screenshots of real pages |

- Responses stay in memory. Don't write them to disk, not even to a temp folder, unless you delete them in the same session and they never touch the repo.
- When you find a new case, describe its structure in [cms-reference](../../../docs/engineering/cms-reference.md) and write a **synthetic** fixture ([testing](../../../docs/engineering/testing.md#fixtures)).

## After testing

- Check `git status`: no new files with real content.
- Clear any temp files you created.
- Report results as structure and counts only.

## Checklist

- [ ] `GIU_LIVE=1` set explicitly; credentials only from env vars; nothing printed
- [ ] Only allow-listed, read-only requests, through the project client
- [ ] Stopped on the first 401; no retries
- [ ] A small number of spaced requests
- [ ] No real HTML, names, IDs, messages or screenshots saved or committed
- [ ] New cases turned into synthetic fixtures and documented
