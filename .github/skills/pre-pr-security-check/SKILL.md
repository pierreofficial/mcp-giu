---
name: pre-pr-security-check
description: Use before opening or updating any pull request in this repository. Checks for secrets and personal data, real CMS HTML in fixtures, allow-list changes, logging of secrets, user isolation, and that docs were updated. The repository will become public, so everything committed must be safe to publish.
---

# Pre-PR security check

Run this on the full diff against `main` before every PR. The repository is private now but will be made public before launch ([security](../../../docs/engineering/security.md), [launch checklist](../../../docs/engineering/operations.md#launch-checklist)), and git history is forever.

## 1. Look at the whole diff

```powershell
git fetch origin
git --no-pager diff --stat origin/main...HEAD
git --no-pager diff origin/main...HEAD
git status --short   # no untracked files you didn't mean to add
```

## 2. Secrets

Search the diff (added lines) for:

- Passwords, tokens, keys: `password`, `passwd`, `secret`, `token`, `api_key`, `Authorization:`, `Bearer `, `NTLM `, `ASP.NET_SessionId`, long hex or base64 strings (an NT hash is 32 hex characters).
- Domain-qualified usernames (`DOMAIN\user`), e-mail addresses.
- `.env` files or any credentials file. `.env*` must be git-ignored.

```powershell
git --no-pager diff origin/main...HEAD | Select-String -Pattern 'password\s*[=:]|secret\s*[=:]|token\s*[=:]|Bearer |NTLM |ASP\.NET_SessionId|\b[0-9a-fA-F]{32}\b|[A-Za-z]+\\[A-Za-z0-9._-]+|@[A-Za-z0-9-]+\.[A-Za-z]'
```

Inspect each hit. Test values must be obviously fake (`fake-password`, `00000000000000000000000000000000`).

## 3. Personal data and real CMS content

- No real names of students, TAs or instructors; no student IDs (look for long digit runs or ID-like patterns); no real chat messages, announcement text or file contents.
- Fixtures under `tests/fixtures/` are hand-written synthetic HTML with fake names ([testing](../../../docs/engineering/testing.md#fixtures)). If a fixture looks copied from the live CMS (long real-looking text, real names, ViewState blobs), remove it.
- No screenshots of real pages.
- Course IDs, season IDs and URL patterns are fine.

## 4. Requests to the CMS

- Did the diff touch the allow-list or add a new CMS request? Then:
  - It is read-only and documented in [cms-reference](../../../docs/engineering/cms-reference.md#allowed-and-blocked-requests).
  - A TDR covers any new POST or new path pattern ([T08](../../../docs/tdr/T08-read-only-request-allow-list.md)).
  - Tests prove `Goajax2`, `senddata1`, `DeleteaPost`, SignalR and postbacks are still blocked.
- No code calls `requests`/`httpx` toward the CMS outside `cms/`.
- No retry on 401 was introduced anywhere (including the worker, which must not talk to the CMS at all; [T09](../../../docs/tdr/T09-web-owns-cms-worker-has-no-credentials.md)).

## 5. Logging and output

- New log lines follow the [logging rules](../../../docs/engineering/security.md#logging-rules): no passwords, hashes, keys, tokens, cookies, usernames, message or file contents.
- Errors returned to tools contain no stack traces or secrets.
- Secret values use the redacting types.
- The log-scrubbing test still passes.

## 6. Isolation and vault

- New per-user data has a `user_id` and every query filters by it; an isolation test covers it.
- Shared file content is only returned through the access rule ([T06](../../../docs/tdr/T06-shared-file-cache-access-rule.md)).
- Vault changes keep the key out of the database and logs ([T04](../../../docs/tdr/T04-nt-hash-vault-per-connection-key.md)).

## 7. Docs and tests

- Tests pass locally.
- Affected PRDs, TDRs and engineering docs updated ([AGENTS.md](../../../AGENTS.md)); new docs indexed in [docs/README.md](../../../docs/README.md).

## Checklist

- [ ] Whole diff and untracked files reviewed
- [ ] No secrets, credentials files or real-looking hashes
- [ ] No personal data or real CMS HTML; fixtures synthetic
- [ ] Allow-list unchanged, or changed with docs, TDR and tests
- [ ] No 401 retries; worker has no CMS access
- [ ] Logs and errors free of secrets and content
- [ ] Isolation covered for new per-user data
- [ ] Docs and tests updated; tests pass
