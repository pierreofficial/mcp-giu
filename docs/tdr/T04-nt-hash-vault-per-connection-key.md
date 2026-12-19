---
id: T04
title: NT-hash vault with a per-connection key
status: Accepted
date: 2026-12-19
related_prds: [P07, P08]
---

# T04: NT-hash vault with a per-connection key

## Context

The hosted server ([T02](T02-hosted-remote-mcp-as-production.md)) must log in to the CMS as each student, again and again, without asking them to type their password each time. CMS sessions expire after inactivity, and a fresh NTLM login takes about 2.3 s. So the server must keep *something* that lets it log in.

Facts that shape the decision:

- **NTLM can log in with the NT hash alone** (verified on 2026-12-19). The NT hash is MD4 of the UTF-16LE password. It can't be typed into ordinary login pages (webmail, the university portal), but it **can** log in to NTLM services, so it is still a secret.
- A student may connect several AI clients (Claude, VS Code, ...). Each OAuth connection gets its own tokens.
- The server's database, backups or host could be compromised. A stolen database alone must not reveal usable credentials.
- A 401 for a stale password must not be retried, or the university's Active Directory may lock the account.

## Decision

1. **Only the NT hash is stored, never the plain password.** The plain password lives in memory only for the duration of the login request, long enough to compute the hash and make one NTLM check.
2. **Each connection has its own vault entry,** encrypted with a **random per-connection key that is not stored on the server.**
3. **The key travels inside the student's OAuth tokens** (access and refresh), which only their AI client holds. On each request, the server takes the key from the token, decrypts the hash in memory, and uses or refreshes the student's CMS session.
4. **One login per connection.** Each connection has its own entry and key. Disconnecting one leaves the others working.
5. **Deletion:** disconnect or logout deletes the entry and revokes its tokens. Entries unused for 90 days are deleted. Refresh tokens last 90 days to match.
6. **Password change:** the first 401 marks the entry invalid, stops all retries, and tells the AI "your university password changed, reconnect the connector".
7. **Secrets never appear in logs, errors, tool output or backups in plain form.** Backups only contain encrypted entries, useless without the tokens.
8. **Only the web process ever decrypts the vault.** The worker never sees credentials or keys ([T09](T09-web-owns-cms-worker-has-no-credentials.md)).

### Proposed mechanism (to be confirmed in M6)

- Encryption: an authenticated cipher (AES-256-GCM) with a 256-bit random key per connection and the connection ID as associated data.
- Tokens: opaque random strings that embed the token ID and the vault key. The server stores only a hash of each token, never the token or the key.
- On refresh, the new tokens carry the same key.
- In memory, the decrypted hash lives in the student's live NTLM session object in the web process and is dropped when the session is evicted.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: NT hash encrypted with a per-connection key held only in the token** | Stolen DB or backup alone is useless; no plain password stored; disconnect = deletion; one compromised client doesn't affect others | Server can't log in without a live request carrying the token (no background work), see [T10](T10-on-demand-announcement-tracking.md); key handling is custom work | **Chosen** |
| B: Plain password encrypted with a server-wide key | Simple; allows background polling | A stolen DB + server key reveals every password, usable on every university service | Rejected |
| C: NT hash encrypted with a server-wide key | Hash not usable on web logins | A stolen DB + server key still gives NTLM access to every account | Rejected |
| D: Per-**user** key (shared by all of a student's connections) | One entry per student | Disconnecting one client means re-keying the others; a leaked token from one client unlocks all | Rejected in favour of per-connection |
| E: Store nothing; ask for the password at every session expiry | Nothing stored | Breaks the "log in once" experience, especially on mobile | Rejected |
| F: Keep only the CMS session cookie | No credential stored | Sessions expire after inactivity; NTLM is connection-bound | Rejected |

## Consequences

- **Positive:** A database or backup leak alone doesn't expose credentials. Students can revoke access per client. The plain password never touches disk.
- **Negative / trade-offs:**
  - The server can't contact the CMS for a student unless that student's request is in progress, or their live session is still in memory. No background polling, no push notifications ([T10](T10-on-demand-announcement-tracking.md)).
  - A stolen **token plus** database gives NTLM access to that student's account until disconnect or a password change. Tokens must be protected as secrets on our side too (never logged).
  - Server restarts drop the live sessions; the next request re-authenticates from the vault (about 2.3 s).
  - Students must be told plainly what is stored ([P08](../prd/P08-privacy-and-trust.md)).
- **Follow-up work:** M6 implements the vault, token format, disconnect and expiry; tests in [testing](../engineering/testing.md#security-and-isolation-tests).

## Evidence

- NTLM login with the NT hash alone verified against the CMS on 2026-12-19.
- A fresh login takes about 2.3 s, so a live session per student is reused.

## Open points

- **Several connections and a password change.** Each connection's entry holds the old hash. If each one is allowed its own "first 401", a student with three connections causes three bad attempts. Proposed: the first 401 for a username invalidates all entries for that username. To decide in M6.
- **One live CMS session per student vs. one entry per connection.** The plan keeps one reused session per student. Which connection's entry (re)authenticates it, and whether the session is shared across connections, is decided in M6.
- **Token format inside the SDK.** How the key is embedded in tokens issued through the `mcp` SDK's OAuth provider ([T03](T03-python-fastmcp-streamable-http.md)).
- **Access-token lifetime** (only the 90-day refresh token lifetime is set).

## Related

- PRDs: [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [T02](T02-hosted-remote-mcp-as-production.md), [T09](T09-web-owns-cms-worker-has-no-credentials.md), [T10](T10-on-demand-announcement-tracking.md)
- Engineering: [security](../engineering/security.md#password-vault), [data-model](../engineering/data-model.md#identity-and-vault)
